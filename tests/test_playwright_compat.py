import asyncio
import json
import os
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from Framework.Built_In_Automation.Sequential_Actions.action_declarations.playwright import (
    declarations,
)
from Framework.Built_In_Automation.Shared_Resources import LocateElement
from Framework.Built_In_Automation.Web.Playwright import (
    BuiltInFunctions as playwright_actions,
)
from Framework.Built_In_Automation.Sequential_Actions import sequential_actions


def _chrome_options():
    if os.environ.get("CHROME_BIN"):
        return {"executable_path": os.environ["CHROME_BIN"]}
    return {"channel": "chrome"}


def test_declaration_parity_and_callables():
    excluded = {
        "click and hold",
        "validate table",
        "validate table row size",
        "validate table column size",
        "playwright",
    }
    from Framework.Built_In_Automation.Sequential_Actions.action_declarations.selenium import (
        declarations as selenium,
    )

    assert len(declarations) == 55
    assert {item["name"] for item in declarations} == {
        item["name"] for item in selenium
    } - excluded
    assert all(
        callable(getattr(playwright_actions, item["function"], None))
        for item in declarations
    )
    assert (
        sum(
            item["module"] == "playwright"
            for item in sequential_actions.actions.values()
        )
        == 55
    )


def test_playwright_module_loads():
    assert sequential_actions.load_sa_modules("playwright") == "passed"
    assert sequential_actions.playwright is playwright_actions


def test_review_routing_and_selenium_ownership(monkeypatch):
    monkeypatch.setattr(playwright_actions.sr, "Test_Shared_Variables", lambda name: name == "dependency")
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda name, **_: {"Browser": "Chrome"})
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as selenium

    values = {"zeuz_browser_driver": "playwright", "zeuz_active_browser_backend": "playwright"}
    monkeypatch.setattr(sequential_actions.sr, "Get_Shared_Variables", lambda name, **_: values.get(name))
    monkeypatch.setattr(sequential_actions.sr, "Set_Shared_Variables", lambda name, value, **_: values.__setitem__(name, value))
    monkeypatch.setattr(sequential_actions.sr, "Shared_Variable_Export", lambda: values)
    screenshots = []
    monkeypatch.setattr(sequential_actions.CommonUtil, "set_screenshot_vars", lambda values: screenshots.append(values.copy()))
    driver = object()
    monkeypatch.setattr(selenium, "selenium_details", {"web": {"driver": driver}})
    monkeypatch.setattr(selenium, "selenium_driver", None)
    monkeypatch.setattr(selenium, "current_driver_id", None)
    for backend in ("selenium", "playwright"):
        for subfield in ("selenium action", "playwright action"):
            assert sequential_actions._route_playwright_action("click", subfield, [
                ("browser driver", "optional parameter", backend)
            ]) == backend + " action"
    assert selenium.Switch_Browser([("driver_id", "optional parameter", "web")]) == "passed"
    assert values["zeuz_browser_backends"] == {"web": "selenium"}
    assert screenshots[-1]["common_driver"] is driver
    assert screenshots[-1]["zeuz_active_browser_backend"] == "selenium"
    assert sequential_actions._route_playwright_action("switch browser", "selenium action", [
        ("driver_id", "optional parameter", "web")
    ]) == "selenium action"


def test_review_extension_failure_and_xpath_case(monkeypatch):
    monkeypatch.setattr(playwright_actions.sr, "Test_Shared_Variables", lambda name: name == "dependency")
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda name, **_: {"Browser": "Chrome"})
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as selenium

    monkeypatch.setattr(selenium, "ChromeExtensionDownloader", lambda **_: SimpleNamespace(
        setup_chrome_extension_download=lambda **_: None))
    assert selenium.parse_and_verify_datatype("addextension", repr(["a" * 32])) == []
    assert LocateElement._construct_query([("XPath", "element parameter", "//button")]) == ("//button", "xpath")


def test_review_text_classifier_and_image_paste(monkeypatch):
    import pyperclip
    from Framework.AI import NLP

    seen = []
    element = SimpleNamespace(inner_text=lambda: "  success  \n\nnext", focus=lambda: seen.append("focus"),
                              evaluate=lambda script, value: seen.append(value))
    monkeypatch.setattr(playwright_actions, "_element", lambda *_args, **_: element)
    monkeypatch.setattr(NLP, "binary_classification", lambda message, labels, confidence: seen.append(
        (message, labels, confidence)) or {"status": "passed"})
    assert playwright_actions.Validate_Text([
        ("validate full text", "action", "unused"), ("success", "text classifier offset", "0.8")
    ]) == "passed"
    assert seen[-1] == ("success   next", ["success"], 0.8)
    def failed_press(combo):
        seen.append(combo)
        raise RuntimeError("paste failed")
    monkeypatch.setattr(playwright_actions, "get_page", lambda: SimpleNamespace(
        keyboard=SimpleNamespace(press=failed_press), evaluate=lambda _: True))
    monkeypatch.setattr(pyperclip, "paste", lambda: "fallback")
    assert playwright_actions.Keystroke_For_Element([
        ("id", "element parameter", "input"), ("keystroke keys", "action", "CTRL+V"),
        ("paste image", "optional parameter", "true")
    ]) == "passed"
    assert seen[-3:] == ["focus", "Meta+v", "fallback"]


def test_review_network_static_filters(monkeypatch):
    logs = []
    state = {"capturing_network": True, "network": [
        {"url": "https://example.test/" + suffix, "status": 200, "method": "GET", "mimeType": mime}
        for suffix, mime in [("a.txt", "text/plain"), ("a.webp", ""), ("a.eot", ""),
                             ("image?id=1", "image/png"), ("font", "application/x-font-ttf"),
                             ("api", "application/json")]
    ]}
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda _, value: logs.extend(value))
    assert playwright_actions.capture_network_log([
        ("capture network log", "action", "stop"), ("save", "input parameter", "logs")
    ]) == "passed"
    assert [item["url"] for item in logs] == ["https://example.test/api"]


def test_review_clipboard_variable_and_multiple_tabs(monkeypatch, tmp_path):
    image = tmp_path / "image.png"
    image.write_bytes(b"image bytes")
    captured = []
    context = SimpleNamespace(pages=[], grant_permissions=lambda *args, **kwargs: None,
                              wait_for_event=lambda *args, **kwargs: None)
    state = {"context": context}
    class Page:
        url = "https://example.test"
        def __init__(self, title):
            self.name = title
        def title(self):
            return self.name
        def is_closed(self):
            return False
        def close(self):
            context.pages.remove(self)
        def evaluate(self, script, value):
            captured.append(value)
    pages = [Page(name) for name in ("first", "second", "third")]
    context.pages = pages.copy()
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    monkeypatch.setattr(playwright_actions, "get_page", lambda: pages[0])
    monkeypatch.setattr(playwright_actions, "_wire_page", lambda *_: None)
    monkeypatch.setattr(playwright_actions, "_set_active", lambda *_: None)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda name: str(image))
    for value in (str(image), "image_variable"):
        assert playwright_actions.copy_image_into_browser([
            ("image variable", "input parameter", value)
        ]) == "passed"
        assert captured[-1] == {"data": "aW1hZ2UgYnl0ZXM=", "mime": "image/png"}
    assert playwright_actions.close_tab([("tabs", "optional parameter", "[0, 2]")]) == "passed"
    assert context.pages == [pages[1]]
    context.pages = pages.copy()
    assert playwright_actions.close_tab([("tabs", "optional parameter", "['first', 'third']")]) == "passed"
    assert context.pages == [pages[1]]
    context.pages = pages.copy()
    pages[0].name = "third backup"
    assert playwright_actions.close_tab([
        ("*window title", "element parameter", "third"),
        ("window index", "element parameter", "0"),
        ("tabs", "optional parameter", "['third']"),
    ]) == "passed"
    assert context.pages == pages[:2]


def test_review_electron_ports(monkeypatch):
    import socket
    monkeypatch.setattr(playwright_actions.sr, "Test_Shared_Variables", lambda name: name == "dependency")
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda name, **_: {"Browser": "Chrome"})
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as selenium

    sockets, ports, closed = [], [], []
    def launch(**kwargs):
        port = int(next(arg.split("=", 1)[1] for arg in kwargs["options"].arguments
                        if arg.startswith("--remote-debugging-port=")))
        sock = socket.socket()
        sockets.append(sock)
        sock.bind(("127.0.0.1", port))
        ports.append(port)
        return SimpleNamespace(implicitly_wait=lambda _: None, quit=lambda: closed.append(port))
    monkeypatch.setenv("WDM_ARCHITECTURE", "x64")
    monkeypatch.setattr(selenium.webdriver, "Chrome", launch)
    monkeypatch.setattr(selenium, "ChromeDriverManager", lambda **_: SimpleNamespace(install=lambda: "/tmp/chromedriver"))
    monkeypatch.setattr(selenium.ConfigModule, "get_config_value", lambda *_: "/tmp/chromedriver")
    monkeypatch.setattr(selenium, "_publish_active_browser", lambda: None)
    monkeypatch.setattr(selenium.Shared_Resources, "Set_Shared_Variables", lambda *_: None)
    monkeypatch.setattr(selenium.CommonUtil, "set_screenshot_vars", lambda *_: None)
    monkeypatch.setattr(selenium, "selenium_details", {})
    monkeypatch.setattr(selenium, "selenium_driver", None)
    monkeypatch.setattr(selenium, "current_driver_id", None)
    try:
        for driver_id in ("one", "two", "one"):
            assert selenium.Open_Electron_App([
                (selenium.platform.system().lower(), "input parameter", "/tmp/electron"),
                ("driverid", "optional parameter", driver_id)
            ]) == "passed"
            assert selenium.selenium_details[driver_id]["remote-debugging-port"] == ports[-1]
            assert selenium.selenium_details[driver_id]["driver"] is selenium.selenium_driver
        assert ports[0] != ports[1]
        assert closed == [ports[0]]
    finally:
        for sock in sockets:
            sock.close()


def test_review_browser_action_parity(page, monkeypatch):
    context = page.context.browser.new_context()
    tab = context.new_page()
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    saved = {}
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda name, value: saved.__setitem__(name, value) or "passed")
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_args, **_: 0)
    try:
        tab.set_content('''<input id="text" readonly><input id="check" type="checkbox" style="pointer-events:none">
            <div id="root"><span class="item" value="one">keep</span><span class="item" value="two">drop</span></div>
            <table><tr><th>heading</th></tr><tr><td>cell</td></tr></table>
            <div style="height:2000px"></div><div id="bottom">bottom</div><div style="height:2000px"></div>
            <script>window.events=[]; document.querySelector('#text').addEventListener('input', () => events.push('input'));
            document.querySelector('#text').addEventListener('change', () => events.push('change'));</script>''')
        text = "  text ` ${literal}  "
        assert playwright_actions.Enter_Text_In_Text_Box([
            ("id", "element parameter", "text"), ("text", "action", text), ("use js", "optional parameter", "true")
        ]) == "passed"
        assert tab.locator("#text").input_value() == text
        assert tab.evaluate("events") == ["input", "change"]
        assert playwright_actions.check_uncheck([
            ("id", "element parameter", "check"), ("check uncheck", "action", "check"), ("use js", "optional parameter", "yes")
        ]) == "passed"
        assert tab.locator("#check").is_checked()
        assert playwright_actions._return_attribute(tab.locator("#check"), "checked") == "True"
        assert playwright_actions._return_attribute(tab.locator(".item").first, "tag") == "span"
        assert playwright_actions._return_attribute(tab.locator(".item").first, "value") == "one"
        rows = [("id", "element parameter", "root"),
                ("attributes", "target parameter", 'class="item", return="text", return_contains="keep"'),
                ("attributes", "target parameter", 'class="item", return="value"'),
                ("save attribute values in list", "action", "values")]
        assert playwright_actions.save_attribute_values_in_list(rows) == "passed"
        assert saved["values"] == [["keep", "one"], [None, "two"]]
        assert playwright_actions.save_attribute_values_in_list(rows + [("paired", "optional parameter", "no")]) == "passed"
        assert saved["values"] == [["keep", None], ["one", "two"]]
        assert playwright_actions.save_web_elements_in_list([
            ("id", "element parameter", "root"),
            ("attributes", "target parameter", 'class="item", return_contains(text="keep"), return_does_not_contain(value="two")'),
            ("save web elements in list", "action", "elements")
        ]) == "passed"
        assert [element.inner_text() for element in saved["elements"]] == ["keep"]
        assert playwright_actions.Extract_Table_Data([
            ("tag", "element parameter", "table"), ("extract table data", "action", "table")
        ]) == "passed"
        assert saved["table"] == [[], ["cell"]]
        rows = [("id", "element parameter", "bottom"), ("scroll element to top", "action", ""),
                ("additional scroll", "optional parameter", "0")]
        assert playwright_actions.scroll_to_element(rows) == "passed"
        assert abs(tab.locator("#bottom").bounding_box()["y"]) < 1
        assert playwright_actions.scroll_to_element(rows + [("align to top", "optional parameter", "false")]) == "passed"
        box = tab.locator("#bottom").bounding_box()
        assert abs(box["y"] + box["height"] - tab.evaluate("innerHeight")) < 1
        # The synchronous click completes because the next action handles its dialog immediately.
        state = {}
        monkeypatch.setattr(playwright_actions, "_state", lambda: state)
        monkeypatch.setattr(playwright_actions.CommonUtil, "current_action_no", "1")
        monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_args, **_: [[], [
            ("handle alert", "action", "send text=answer")]])
        tab.on("dialog", lambda dialog: playwright_actions._on_dialog(state, dialog))
        assert tab.evaluate("prompt('question')") == "answer"
        assert playwright_actions.Handle_Browser_Alert([("handle alert", "action", "get text=alert")]) == "passed"
        assert saved["alert"] == "question"
        monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
        tab.evaluate("setTimeout(() => { window.answer = prompt('delayed'); }, 100)")
        assert playwright_actions.Handle_Browser_Alert([
            ("handle alert", "action", "accept"),
            ("prompt text", "input parameter", "delayed answer"),
            ("delayed_message", "save parameter", ""),
            ("wait", "optional parameter", "2"),
        ]) == "passed"
        assert tab.evaluate("window.answer") == "delayed answer"
        assert saved["delayed_message"] == "delayed"
    finally:
        context.close()


def test_backend_routing(monkeypatch):
    values = {}
    monkeypatch.setattr(
        sequential_actions.sr,
        "Get_Shared_Variables",
        lambda name, **_: values.get(name, "zeuz_failed"),
    )

    assert (
        sequential_actions._route_playwright_action("click", "selenium action", [])
        == "selenium action"
    )
    assert (
        sequential_actions._route_playwright_action("", "selenium conditional action", [])
        == "selenium conditional action"
    )
    values["zeuz_browser_driver"] = "PlAyWrIgHt"
    assert (
        sequential_actions._route_playwright_action("click", "selenium action", [])
        == "playwright action"
    )
    assert (
        sequential_actions._route_playwright_action("", "selenium conditional action", [])
        == "playwright conditional action"
    )
    assert (
        sequential_actions._route_playwright_action("", "playwright conditional action", [])
        == "playwright conditional action"
    )
    assert (
        sequential_actions._route_playwright_action("click", "playwright action", [])
        == "playwright action"
    )
    assert (
        sequential_actions._route_playwright_action(
            "open electron app", "selenium action", []
        )
        == "selenium action"
    )
    assert (
        sequential_actions._route_playwright_action(
            "open electron app", "playwright action", []
        )
        == "selenium action"
    )
    assert (
        sequential_actions._route_playwright_action(
            "accessibility test", "playwright action", []
        )
        == "selenium action"
    )
    values["zeuz_active_browser_backend"] = "selenium"
    values["zeuz_browser_backends"] = {"electron": "selenium", "web": "playwright"}
    assert (
        sequential_actions._route_playwright_action("click", "selenium action", [])
        == "selenium action"
    )
    assert (
        sequential_actions._route_playwright_action(
            "switch browser",
            "selenium action",
            [("driver_id", "optional parameter", "web")],
        )
        == "playwright action"
    )


def test_routed_common_wait_receives_normalized_action_row(monkeypatch):
    rows = [
        ("*class", "parent parameter", "navbar-expand-lg container-fluid navbar"),
        ("*class", "element parameter", "small-nav"),
        ("wait", "selenium action", "30"),
    ]
    captured = []
    values = {
        "zeuz_browser_driver": "playwright",
        "zeuz_prettify_limit": 500,
        "action_timeout": 5,
    }
    monkeypatch.setattr(
        sequential_actions.sr,
        "Get_Shared_Variables",
        lambda name, **_: values.get(name, "zeuz_failed"),
    )
    monkeypatch.setattr(
        sequential_actions.sr, "Set_Shared_Variables", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(sequential_actions.sr, "Shared_Variable_Export", lambda: {})
    monkeypatch.setattr(sequential_actions, "load_sa_modules", lambda _module: None)
    monkeypatch.setattr(
        sequential_actions,
        "playwright",
        SimpleNamespace(get_driver=lambda: object()),
        raising=False,
    )
    monkeypatch.setattr(
        sequential_actions.common,
        "shared_variable_to_value",
        lambda data_set: data_set,
    )
    monkeypatch.setattr(
        sequential_actions.common,
        "Wait_For_Element",
        lambda data_set: captured.extend(data_set) or "passed",
    )
    monkeypatch.setattr(
        sequential_actions.ConfigModule,
        "get_config_value",
        lambda *_args, **_kwargs: "false",
    )
    monkeypatch.setattr(
        sequential_actions.CommonUtil,
        "TakeScreenShot",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        sequential_actions.CommonUtil,
        "set_screenshot_vars",
        lambda *_args, **_kwargs: None,
    )

    assert sequential_actions.Action_Handler(rows, rows[-1]) == "passed"
    assert ("wait", "action", "30") in captured


@pytest.mark.parametrize("timeout", [0, 5])
def test_common_sleep_captures_on_playwright_worker(monkeypatch, timeout):
    calls = []
    values = {
        "zeuz_browser_driver": "playwright",
        "zeuz_active_browser_backend": "playwright",
        "zeuz_prettify_limit": 500,
    }

    class FakePage:
        pass

    FakePage.__module__ = "playwright.sync_api._generated"
    values["playwright_page"] = FakePage()
    monkeypatch.setattr(sequential_actions, "_action_worker", None)
    monkeypatch.setattr(sequential_actions, "_get_action_timeout", lambda: timeout)
    monkeypatch.setattr(sequential_actions, "load_testing", False)
    monkeypatch.setattr(sequential_actions.CommonUtil, "load_testing", False)
    monkeypatch.setattr(sequential_actions.CommonUtil, "screen_capture_type", "none")
    monkeypatch.setattr(sequential_actions.CommonUtil, "screen_capture_driver", None)
    monkeypatch.setattr(sequential_actions.sr, "Get_Shared_Variables",
                        lambda name, **_: values.get(name, "zeuz_failed"))
    monkeypatch.setattr(sequential_actions.sr, "Set_Shared_Variables",
                        lambda name, value, **_: values.__setitem__(name, value))
    monkeypatch.setattr(sequential_actions.sr, "Shared_Variable_Export", lambda: values)
    monkeypatch.setattr(sequential_actions, "load_sa_modules", lambda _: None)
    monkeypatch.setattr(sequential_actions.common, "shared_variable_to_value", lambda rows: rows)
    monkeypatch.setattr(sequential_actions.ConfigModule, "get_config_value", lambda *args: "true")

    def record(stage):
        calls.append((stage, threading.get_ident()))

    monkeypatch.setattr(sequential_actions.common, "Sleep", lambda _: record("action") or "passed")
    monkeypatch.setattr(sequential_actions.CommonUtil, "TakeScreenShot",
                        lambda *args, pre_action=False: record("before" if pre_action else "after"))

    def setup(_):
        return threading.get_ident()

    setup._zeuz_thread_affine = True
    owner = sequential_actions._run_action_with_timeout(setup, [])
    try:
        rows = [("sleep", "common action", "0")]
        assert sequential_actions.Action_Handler(rows, rows[-1], _bypass_bug=False) == "passed"
        assert calls == [(stage, owner) for stage in ("before", "action", "after")]
    finally:
        sequential_actions._action_worker.retire()


def test_selenium_conditional_uses_active_playwright_driver(monkeypatch):
    page = object()
    values = {"zeuz_browser_driver": "playwright"}
    seen = []
    caller_thread = threading.get_ident()
    monkeypatch.setattr(
        sequential_actions.sr,
        "Get_Shared_Variables",
        lambda name, **_: values.get(name, "zeuz_failed"),
    )
    monkeypatch.setattr(sequential_actions, "load_sa_modules", lambda _module: None)
    monkeypatch.setattr(
        sequential_actions,
        "playwright",
        SimpleNamespace(get_driver=lambda: page),
        raising=False,
    )
    monkeypatch.setattr(
        sequential_actions.LocateElement,
        "Get_Element",
        lambda _rows, driver, **_: seen.append(
            (driver, threading.get_ident())
        ) or object(),
    )

    result, _skip = sequential_actions.Conditional_Action_Handler(
        [[
            ("id", "element parameter", "button1"),
            ("true", "selenium conditional action", ""),
        ]],
        0,
    )

    assert result == "passed"
    assert seen[0][0] is page
    assert seen[0][1] != caller_thread


def test_action_worker_keeps_affinity_after_timeout():
    worker = sequential_actions._ActionTimeoutWorker()
    thread_ids = []

    def slow():
        thread_ids.append(threading.get_ident())
        time.sleep(0.05)

    with pytest.raises(TimeoutError):
        worker.run(slow, (), 0.01)
    assert (
        worker.run(lambda: thread_ids.append(threading.get_ident()) or "passed", (), 1)
        == "passed"
    )
    assert len(set(thread_ids)) == 1


def test_switch_iframe_resets_then_selects_locator(monkeypatch):
    frame = object()
    state = {"page": object(), "frame": object(), "frame_stack": [object()]}
    seen = []
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    monkeypatch.setattr(
        playwright_actions,
        "_element",
        lambda rows, **_: seen.extend(rows) or SimpleNamespace(content_frame=frame),
    )
    monkeypatch.setattr(
        playwright_actions.sr, "Set_Shared_Variables", lambda *_args, **_kwargs: None
    )

    assert playwright_actions.switch_iframe([
        ("index", "iframe parameter", "default content"),
        ("id", "iframe parameter", "frame_two"),
        ("switch iframe", "playwright action", "switch iframe"),
    ]) == "passed"

    assert state["frame"] is frame
    assert state["frame_stack"] == [None]
    assert ("id", "element parameter", "frame_two") in seen
    assert not any(right == "default content" for _, _, right in seen)


def test_go_to_link_clears_previous_iframe(monkeypatch):
    class Page:
        url = "https://example.test/inside-frame"

        def goto(self, url, **kwargs):
            self.url = url
            self.wait_until = kwargs["wait_until"]

    page = Page()
    state = {
        "page": page,
        "frame": object(),
        "frame_stack": [object()],
        "wait_until": "load",
        "wired_pages": {id(page)},
    }
    monkeypatch.setattr(playwright_actions, "_launch", lambda _rows: state)
    monkeypatch.setattr(playwright_actions, "_set_active", lambda _driver_id: None)

    assert playwright_actions.Go_To_Link([
        ("go to link", "playwright action", "https://example.test/login"),
    ]) == "passed"

    assert page.url == "https://example.test/login"
    assert page.wait_until == "load"
    assert state["frame"] is None
    assert state["frame_stack"] == []


def test_go_to_link_navigates_hash_route(monkeypatch):
    class Page:
        url = "https://example.test/#/login"

        def goto(self, url, **kwargs):
            self.gotos.append(url)
            self.goto_wait_until = kwargs["wait_until"]
            self.url = url

        def reload(self, **kwargs):
            self.reload_wait_until = kwargs["wait_until"]

    page = Page()
    page.gotos = []
    state = {
        "page": page,
        "frame": None,
        "frame_stack": [],
        "wait_until": "load",
        "wired_pages": {id(page)},
    }
    monkeypatch.setattr(playwright_actions, "_launch", lambda _rows: state)
    monkeypatch.setattr(playwright_actions, "_set_active", lambda _driver_id: None)

    assert playwright_actions.Go_To_Link([
        ("go to link", "playwright action", page.url),
    ]) == "passed"
    assert page.gotos == [page.url]
    assert page.goto_wait_until == "load"
    assert page.reload_wait_until == "load"


def test_open_new_tab_makes_new_page_active(monkeypatch):
    old_page = object()
    new_page = SimpleNamespace(on=lambda *_args: None)
    state = {
        "page": old_page,
        "frame": object(),
        "frame_stack": [object()],
        "context": SimpleNamespace(new_page=lambda: new_page),
        "wired_pages": set(),
        "page_listener": True,
        "capturing_network": False,
        "downloads": [],
    }
    active_pages = []
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    monkeypatch.setattr(
        playwright_actions,
        "_set_active",
        lambda _driver_id: active_pages.append(state["page"]),
    )

    assert playwright_actions.open_new_tab([
        ("open new tab", "playwright action", "open new tab"),
    ]) == "passed"
    assert state["page"] is new_page
    assert state["frame"] is None
    assert active_pages == [new_page]


def test_reused_browser_applies_element_wait(monkeypatch):
    state = {"page": SimpleNamespace(title=lambda: "Existing page")}
    shared = {}
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {"default": state})
    monkeypatch.setattr(playwright_actions, "_set_active", lambda _driver_id: None)
    monkeypatch.setattr(
        playwright_actions.sr,
        "Get_Shared_Variables",
        lambda name, **_kwargs: {"Browser": "Chrome"}
        if name == "dependency"
        else None,
    )
    monkeypatch.setattr(
        playwright_actions.sr,
        "Set_Shared_Variables",
        lambda name, value, **_kwargs: shared.__setitem__(name, value),
    )

    assert playwright_actions._launch([
        ("wait time to appear element", "optional parameter", "60"),
    ]) is state
    assert shared["element_wait"] == 60.0


@pytest.mark.parametrize("scenario", [
    "delayed_index", "queued_title", "queued_index_zero", "delayed_title",
    "trimmed_title", "partial_title", "negative_index", "missing_title", "missing_index",
    "mixed_title_index", "mixed_title_index_legacy_flag", "mixed_index_title",
    "repeated_index", "repeated_title", "partial_then_exact",
])
def test_switch_tab_keeps_requested_page_and_bridge(page, monkeypatch, scenario):
    context = page.context.browser.new_context()
    original = context.new_page()
    original.set_content("<title>Original</title>")
    bridge_calls = []
    state = {
        "context": context, "page": original, "downloads": [], "capturing_network": False,
        "selenium_bridge": SimpleNamespace(switch_to=SimpleNamespace(window=bridge_calls.append)),
    }
    shared = {}
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {"tabs": state})
    monkeypatch.setattr(playwright_actions._browser_state, "current_driver_id", "tabs")
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_page", None)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda name, **_: shared.get(name))
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda name, value, **_: shared.__setitem__(name, value))
    monkeypatch.setattr(playwright_actions.sr, "Shared_Variable_Export", lambda: shared)
    monkeypatch.setattr(playwright_actions.CommonUtil, "set_screenshot_vars", lambda _: None)
    monkeypatch.setattr(playwright_actions, "_publish_selenium_bridge", lambda _: None)
    try:
        playwright_actions._wire_page(state, original)
        playwright_actions._set_active("tabs")
        bridge_calls.clear()
        frame = object()
        state["frame"], state["frame_stack"] = frame, [frame]
        field, value = "tab title", "Target"
        if scenario in ("delayed_index", "queued_title", "queued_index_zero"):
            original.evaluate("""() => setTimeout(() => {
                const popup = window.open('about:blank');
                popup.document.title = 'Target';
            }, 300)""")
            if scenario.startswith("queued"):
                # Model a Selenium/Python action: the browser runs while events queue.
                time.sleep(0.7)
                assert len(context.pages) == 1
            if scenario == "delayed_index":
                field, value = "window index", "1"
            elif scenario == "queued_index_zero":
                field, value = "tab index", "0"
        elif scenario.startswith("missing"):
            if scenario == "missing_index":
                field, value = "tab index", "99"
        else:
            target = context.new_page()
            assert state["page"] is original and state["frame"] is frame
            assert state["frame_stack"] == [frame]
            target.set_content("<title>Target</title>")
            if scenario == "delayed_title":
                target.evaluate("""() => {
                    document.title = 'Loading';
                    setTimeout(() => document.title = 'Target', 300);
                }""")
            elif scenario == "trimmed_title":
                field, value = "window title", " Target "
            elif scenario == "partial_title":
                field, value = "*tab title", " ARG "
            elif scenario == "negative_index":
                field, value = "tab index", "-1"

        rows = [(field, "input parameter", value),
                ("wait", "optional parameter", "0.05" if scenario.startswith("missing") else "2"),
                ("switch window/tab", "selenium action", "switch window or frame")]
        if scenario in ("mixed_title_index", "mixed_title_index_legacy_flag"):
            target.set_content("<title>SuccessKPI</title>")
            if scenario == "mixed_title_index":
                original.set_content("<title>SuccessKPI</title>")
            rows = [("window title", "element parameter", "SuccessKPI"),
                    ("window index", "element parameter", "0" if scenario.endswith("legacy_flag") else "1"),
                    ("switch window/tab", "selenium action", "switch window/tab")]
            if scenario.endswith("legacy_flag"):
                rows.insert(0, ("playwright", "optional parameter", "true"))
        elif scenario in ("mixed_index_title", "repeated_index"):
            rows.insert(0, ("window index", "element parameter", "0"))
            if scenario == "repeated_index":
                rows[1] = ("window index", "element parameter", "1")
        elif scenario == "repeated_title":
            rows.insert(0, ("window title", "element parameter", "Original"))
        elif scenario == "partial_then_exact":
            rows[0] = ("window title", "element parameter", "get")
            rows.insert(0, ("*window title", "element parameter", "Unused"))
        shared["zeuz_browser_driver"] = "playwright"
        routed = sequential_actions._route_playwright_action(rows[-1][0], rows[-1][1], rows)
        assert sequential_actions.common.get_module_and_function(rows[-1][0], routed)[:2] == (
            "playwright", "switch_window_or_tab",
        )
        result = playwright_actions.switch_window_or_tab(rows)
        if scenario.startswith("missing"):
            assert result == "zeuz_failed"
            assert state["page"] is original and state["frame"] is frame
            assert state["frame_stack"] == [frame]
            assert shared["playwright_page"] is original
            assert bridge_calls == []
            return

        assert result == "passed"
        selected = original if scenario in ("queued_index_zero", "mixed_title_index_legacy_flag") else context.pages[-1]
        assert state["page"] is selected
        assert playwright_actions.get_driver() is selected
        assert state["frame"] is None and state["frame_stack"] == []
        assert shared["playwright_page"] is shared["common_driver"] is selected
        session = context.new_cdp_session(selected)
        try:
            target_id = session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
        finally:
            session.detach()
        assert bridge_calls == [target_id]

        # The same selection helper and bridge alignment serve tab closing/opening.
        if scenario == "trimmed_title":
            assert playwright_actions.close_tab([("tabs", "optional parameter", "[1]")]) == "passed"
            assert playwright_actions.get_page() is original
            assert shared["playwright_page"] is original
            assert len(bridge_calls) == 2 and bridge_calls[-1] != target_id
            assert playwright_actions.open_new_tab([("open new tab", "action", "open new tab")]) == "passed"
            assert playwright_actions.get_page() is context.pages[-1]
            assert len(bridge_calls) == 3
    finally:
        context.close()


def test_tab_wait_rejects_invalid_values(monkeypatch):
    monkeypatch.setattr(playwright_actions, "_state", lambda: {"context": object()})
    for value in ("-1", "nan", "inf", "invalid"):
        with pytest.raises(ValueError):
            playwright_actions._find_page([("timeout", "optional parameter", value)])


@pytest.mark.parametrize("closed_target", ["active", "popup", "last_page", "context", "browser"])
def test_go_to_link_recovers_closed_cached_target(page, monkeypatch, closed_target):
    browser_type = page.context.browser.browser_type
    browser = browser_type.launch(**_chrome_options(), headless=True)
    context = browser.new_context()
    context.add_cookies([{
        "name": "login", "value": "retained", "domain": "example.test", "path": "/",
    }])
    original = context.new_page()
    bridge_calls = []
    bridge = SimpleNamespace(
        switch_to=SimpleNamespace(window=bridge_calls.append),
        quit=lambda: bridge_calls.append("quit"),
    )
    state = {
        "browser": browser, "context": context, "page": original,
        "wait_until": "load", "downloads": [], "capturing_network": False,
        "selenium_bridge": bridge,
    }
    other = {"page": object()}
    shared = {"dependency": {"Browser": "Chromium Headless"}}
    if os.environ.get("CHROME_BIN"):
        shared["dependency"]["Browser"] = "ChromeHeadless"
        monkeypatch.setattr("Framework.Built_In_Automation.Web.Selenium.utils.ChromeForTesting", lambda: SimpleNamespace(
            setup_chrome_for_testing=lambda *_: (os.environ["CHROME_BIN"], None)))
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {
        "portal": state, "other": other,
    })
    monkeypatch.setattr(playwright_actions._browser_state, "current_driver_id", None)
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_page", None)
    monkeypatch.setattr(playwright_actions._browser_state, "_playwright", SimpleNamespace(
        chromium=browser_type,
    ))
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda name, **_: shared.get(name))
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda name, value, **_: shared.__setitem__(name, value))
    monkeypatch.setattr(playwright_actions.sr, "Remove_From_Shared_Variables", lambda name: shared.pop(name, None))
    monkeypatch.setattr(playwright_actions.sr, "Shared_Variable_Export", lambda: shared)
    monkeypatch.setattr(playwright_actions.CommonUtil, "set_screenshot_vars", lambda _: None)
    monkeypatch.setattr(playwright_actions, "_publish_selenium_bridge", lambda _: None)
    monkeypatch.setattr(playwright_actions, "_attach_selenium_bridge", lambda *_: None)
    url = "data:text/html,<title>login</title>"
    try:
        playwright_actions._wire_page(state, original)
        target = context.new_page()
        assert state["page"] is original
        playwright_actions._wire_page(state, target)
        assert state["page"] is target
        playwright_actions._set_active("portal")
        bridge_calls.clear()
        if closed_target == "popup":
            target.close()
        elif closed_target == "last_page":
            original.close()
            target.close()
        elif closed_target == "context":
            context.close()
        elif closed_target == "browser":
            browser.close()

        assert playwright_actions.Go_To_Link([
            ("driver id", "optional parameter", "portal"),
            ("go to link", "selenium action", url),
        ]) == "passed"
        recovered = playwright_actions._browser_state.playwright_details["portal"]
        assert not recovered["page"].is_closed()
        assert recovered["page"].title() == "login"
        assert recovered["page"].url == url
        assert playwright_actions._browser_state.current_driver_id == "portal"
        assert shared["playwright_page"] is recovered["page"]
        assert shared["common_driver"] is recovered["page"]
        assert playwright_actions._browser_state.playwright_details["other"] is other
        if closed_target in ("active", "popup", "last_page"):
            assert recovered is state
            assert recovered["context"] is context
            assert context.cookies()[0]["value"] == "retained"
            session = context.new_cdp_session(recovered["page"])
            try:
                target_id = session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
            finally:
                session.detach()
            assert bridge_calls == [target_id, target_id]
            if closed_target == "popup":
                assert recovered["page"] is original
        else:
            assert recovered is not state
            assert not browser.is_connected()
            assert recovered["browser"].is_connected()
            assert bridge_calls == ["quit"]
    finally:
        recovered = playwright_actions._browser_state.playwright_details.get("portal")
        if recovered is not None and recovered["browser"] is not browser:
            recovered["browser"].close()
        browser.close()


def test_cached_browser_preserves_non_closure_errors(monkeypatch):
    from playwright.sync_api import Error

    context = object()

    def fail_title():
        raise Error("Page crashed")

    state = {
        "page": SimpleNamespace(title=fail_title, is_closed=lambda: False),
        "context": context,
        "browser": SimpleNamespace(is_connected=lambda: True, contexts=[context]),
    }
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {"default": state})
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda _: {"Browser": "Chrome"})

    with pytest.raises(Error, match="Page crashed"):
        playwright_actions._launch([])
    assert playwright_actions._browser_state.playwright_details["default"] is state


def test_go_to_link_v2_retains_driver_tag(monkeypatch):
    monkeypatch.setattr(
        playwright_actions.sr,
        "Test_Shared_Variables",
        lambda name: name == "dependency",
    )
    monkeypatch.setattr(
        playwright_actions.sr,
        "Get_Shared_Variables",
        lambda name, **_: {"Browser": "Chrome"} if name == "dependency" else None,
    )
    from Framework.Built_In_Automation.Web.Selenium import (
        BuiltInFunctions as selenium_actions,
    )

    driver = SimpleNamespace(
        set_page_load_timeout=lambda _timeout: None,
        maximize_window=lambda: None,
    )
    monkeypatch.setattr(selenium_actions.webdriver, "Chrome", lambda **_kwargs: driver)
    monkeypatch.setattr(selenium_actions, "selenium_details", {})
    monkeypatch.setattr(selenium_actions, "current_driver_id", None)
    monkeypatch.setattr(
        selenium_actions.Shared_Resources, "Set_Shared_Variables", lambda *_args: None
    )
    monkeypatch.setattr(
        selenium_actions.Shared_Resources, "Shared_Variable_Export", lambda: {}
    )
    monkeypatch.setattr(selenium_actions.CommonUtil, "ExecLog", lambda *_args: None)
    monkeypatch.setattr(
        selenium_actions.CommonUtil, "set_screenshot_vars", lambda *_args: None
    )

    assert selenium_actions.Go_To_Link_V2.__wrapped__([
        ("driver tag", "optional parameter", "checkout"),
    ]) == "passed"
    assert selenium_actions.current_driver_id == "checkout"
    assert selenium_actions.selenium_details["checkout"]["driver"] is driver


def test_selenium_style_page_up_key(monkeypatch):
    pressed = []
    monkeypatch.setattr(
        playwright_actions,
        "get_page",
        lambda: SimpleNamespace(keyboard=SimpleNamespace(press=pressed.append)),
    )

    assert playwright_actions.Keystroke_For_Element([
        ("keystroke keys", "selenium action", "PAGE_UP"),
    ]) == "passed"
    assert pressed == ["PageUp"]


def test_selenium_cdp_address(monkeypatch):
    monkeypatch.setattr(playwright_actions, "_free_local_port", lambda: 32123)
    arguments = []

    assert playwright_actions._selenium_cdp_address(
        "chrome", None, arguments
    ) == "127.0.0.1:32123"
    assert "--remote-debugging-port=32123" in arguments
    assert playwright_actions._selenium_cdp_address(
        "microsoft edge chromium", "http://localhost:9222", []
    ) == "localhost:9222"
    assert playwright_actions._selenium_cdp_address("firefox", None, []) is None


def test_chrome_launch_uses_chrome_for_testing(monkeypatch):
    class Page:
        def __init__(self, context):
            self.context = context
            self.url = "about:blank"

        def on(self, *_args):
            pass

    class Context:
        pages = []

        def on(self, *_args):
            pass

        def new_page(self):
            return Page(self)

    class Browser:
        def new_context(self, **kwargs):
            captured["context"] = kwargs
            return Context()

    class Chromium:
        def launch(self, **kwargs):
            captured["launch"] = kwargs
            return Browser()

    class ChromeForTesting:
        def setup_chrome_for_testing(self, version, channel):
            captured["version"] = version
            captured["channel"] = channel
            return "/tmp/chrome", "/tmp/chromedriver"

    captured = {}
    shared = {}
    monkeypatch.setattr(playwright_actions._browser_state, "_playwright", SimpleNamespace(chromium=Chromium()))
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {})
    monkeypatch.setattr(
        playwright_actions.sr,
        "Get_Shared_Variables",
        lambda name, **_: {"Browser": "Chrome"} if name == "dependency" else None,
    )
    monkeypatch.setattr(playwright_actions, "_attach_selenium_bridge", lambda *_args: None)
    monkeypatch.setattr(playwright_actions, "_set_active", lambda *_args: None)
    monkeypatch.setattr(
        playwright_actions.sr,
        "Set_Shared_Variables",
        lambda name, value, **_kwargs: shared.__setitem__(name, value),
    )
    monkeypatch.setattr(
        "Framework.Built_In_Automation.Web.Selenium.utils.ChromeForTesting",
        ChromeForTesting,
    )

    state = playwright_actions._launch([
        ("chrome:version", "optional parameter", "beta"),
        ("wait time to appear element", "optional parameter", "60"),
        ("add_argument", "chromium option", '["--disable-popup-blocking"]'),
        ("capabilities", "shared capability", json.dumps({
            "acceptInsecureCerts": True, "pageLoadStrategy": "eager",
            "goog:loggingPrefs": {"performance": "ALL"},
        })),
        ("add_experimental_option", "chromium option", json.dumps({"prefs": {
            "profile.default_content_setting_values.popups": 2,
        }})),
    ])

    assert captured["version"] is None
    assert captured["channel"] == "Beta"
    assert captured["launch"]["executable_path"] == "/tmp/chrome"
    assert "channel" not in captured["launch"]
    assert shared["element_wait"] == 60.0
    assert captured["context"]["ignore_https_errors"] is True
    assert "ignore_default_args" not in captured["launch"]
    assert "--disable-popup-blocking" in captured["launch"]["args"]
    assert state["wait_until"] == "domcontentloaded"
    assert state["selenium_capabilities"]["goog:loggingPrefs"] == {"performance": "ALL"}


@pytest.mark.parametrize("subfield", ["chromium option", "optional option"])
def test_selenium_capability_and_preference_rows_keep_supported_settings(monkeypatch, subfield):
    warnings = []
    monkeypatch.setattr(playwright_actions, "_log", lambda message, level=1: warnings.append(message))
    capabilities, preferences = playwright_actions._selenium_launch_settings([
        ("capabilities", "shared capability", json.dumps({
            "goog:loggingPrefs": {"performance": "ALL"},
            "acceptInsecureCerts": True, "pageLoadStrategy": "eager", "custom:unknown": True,
        })),
        ("add_experimental_option", subfield, json.dumps({
            "prefs": {"profile.default_content_setting_values.popups": 1,
                      "profile.default_content_setting_values.notifications": 1,
                      "profile.default_content_setting_values.redirects": 1},
            "unknownOption": True,
        })),
    ], "chromeheadless")
    assert capabilities == {"goog:loggingPrefs": {"performance": "ALL"},
                            "acceptInsecureCerts": True, "pageLoadStrategy": "eager"}
    assert preferences == {"popups": 1, "notifications": 1}
    assert len(warnings) == 3
    assert "custom:unknown" in warnings[0]
    assert "profile.default_content_setting_values.redirects" in warnings[1]
    assert "unknownOption" in warnings[2]


@pytest.mark.parametrize("row", [
    ("capabilities", "shared capability", '[]'),
    ("capabilities", "shared capability", '{"goog:loggingPrefs": []}'),
    ("capabilities", "shared capability", '{"goog:loggingPrefs": {"performance": "bad"}}'),
    ("capabilities", "shared capability", '{"acceptInsecureCerts": "true"}'),
    ("capabilities", "shared capability", '{"pageLoadStrategy": "bad"}'),
    ("add_experimental_option", "chromium option", '{"prefs": []}'),
    ("add_experimental_option", "chromium option", '{"prefs": {"profile.default_content_setting_values.notifications": true}}'),
    ("add_experimental_option", "chromium option", '{"prefs": {"profile.default_content_setting_values.popups": 3}}'),
])
def test_selenium_launch_settings_reject_invalid_values(row):
    with pytest.raises(ValueError):
        playwright_actions._selenium_launch_settings([row], "chromeheadless")


def test_repeated_selenium_option_dictionaries_keep_the_last_row():
    capabilities, preferences = playwright_actions._selenium_launch_settings([
        ("capabilities", "shared capability", '{"goog:loggingPrefs": {"performance": "ALL"}}'),
        ("capabilities", "shared capability", '{"acceptInsecureCerts": false}'),
        ("add_experimental_option", "chromium option", '{"prefs": {"profile.default_content_setting_values.notifications": 1}}'),
        ("add_experimental_option", "chromium option", '{"prefs": {"profile.default_content_setting_values.popups": 2}}'),
    ], "chromeheadless")
    assert capabilities == {"acceptInsecureCerts": False}
    assert preferences == {"popups": 2}


def test_chromium_settings_are_reported_individually_on_firefox(monkeypatch):
    warnings = []
    monkeypatch.setattr(playwright_actions, "_log", lambda message, level=1: warnings.append(message))
    capabilities, preferences = playwright_actions._selenium_launch_settings([
        ("capabilities", "shared capability", '{"goog:loggingPrefs": {"performance": "ALL"}}'),
        ("add_experimental_option", "chromium option", '{"prefs": {"profile.default_content_setting_values.notifications": 1}}'),
    ], "firefoxheadless")
    assert capabilities == preferences == {}
    assert len(warnings) == 2
    assert "goog:loggingPrefs" in warnings[0]
    assert "profile.default_content_setting_values.notifications" in warnings[1]


@pytest.fixture(scope="module")
def browser_policy_server():
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", "/final")
                body = b""
            else:
                self.send_response(200)
                body = b'''<script>setTimeout(() => {
                    window.opened = Boolean(window.open('/child'));
                    window.attempted = true;
                }, 0);</script>''' if self.path == "/final" else b"permissions"
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


@pytest.mark.parametrize("value, expected", [(0, "prompt"), (1, "granted"), (2, "denied")])
def test_selenium_notification_preference_is_scoped_to_its_context(page, browser_policy_server, value, expected):
    context = page.context.browser.new_context(permissions=["geolocation"])
    other = page.context.browser.new_context(permissions=["notifications"])
    try:
        tab, untouched = context.new_page(), other.new_page()
        session = playwright_actions._set_chromium_notifications(context, tab, value)
        tab.goto(browser_policy_server)
        untouched.goto(browser_policy_server)
        notification = "navigator.permissions.query({name: 'notifications'}).then(p => p.state)"
        assert tab.evaluate(notification) == expected
        assert tab.evaluate("navigator.permissions.query({name: 'geolocation'}).then(p => p.state)") == "granted"
        assert untouched.evaluate(notification) == "granted"
        replacement = context.new_page()
        tab.close()
        replacement.goto(browser_policy_server)
        assert replacement.evaluate(notification) == expected
        session.detach()
    finally:
        context.close()
        other.close()


@pytest.mark.parametrize("popups, arguments, allowed", [
    (0, [], False), (1, [], True), (2, [], False),
    (2, ["--disable-popup-blocking"], True),
])
def test_selenium_launch_rows_apply_browser_policies(page, browser_policy_server, monkeypatch, popups, arguments, allowed):
    monkeypatch.setattr(playwright_actions._browser_state, "_playwright", SimpleNamespace(
        chromium=page.context.browser.browser_type))
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {})
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda name, **_: {
        "Browser": "ChromeHeadless"} if name == "dependency" else None)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_args, **_kwargs: "passed")
    monkeypatch.setattr(playwright_actions, "_attach_selenium_bridge", lambda *_args: None)
    monkeypatch.setattr(playwright_actions, "_set_active", lambda *_args: None)
    monkeypatch.setattr("Framework.Built_In_Automation.Web.Selenium.utils.ChromeForTesting", lambda: SimpleNamespace(
        setup_chrome_for_testing=lambda *_args: (os.environ.get("CHROME_BIN"), None)))
    state = playwright_actions._launch([
        ("capabilities", "shared capability", '{"goog:loggingPrefs": {"performance": "ALL"}}'),
        ("add_argument", "chromium option", json.dumps(arguments)),
        ("add_experimental_option", "chromium option", json.dumps({"prefs": {
            "profile.default_content_setting_values.popups": popups,
            "profile.default_content_setting_values.notifications": 1,
            "profile.default_content_setting_values.redirects": 1,
        }})),
    ])
    try:
        tab = state["page"]
        tab.goto(browser_policy_server + "/start")
        tab.wait_for_function("window.attempted === true")
        assert tab.url == browser_policy_server + "/final"
        assert tab.evaluate("window.opened") is allowed
        assert tab.evaluate("navigator.permissions.query({name: 'notifications'}).then(p => p.state)") == "granted"
    finally:
        state["browser"].close()


def test_selenium_performance_capability_preserves_raw_get_log(page, browser_policy_server, monkeypatch):
    driver_path = shutil.which("chromedriver")
    if not driver_path:
        pytest.skip("A matching ChromeDriver is required for the compatibility bridge")
    port = playwright_actions._free_local_port()
    browser = page.context.browser.browser_type.launch(**_chrome_options(), headless=True, args=[
        f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1",
    ])
    state = {}
    try:
        tab = browser.new_page()
        capabilities, preferences = playwright_actions._selenium_launch_settings([
            ("capabilities", "shared capability", '{"goog:loggingPrefs": {"performance": "ALL"}}'),
            ("add_experimental_option", "chromium option", '{"prefs": {"profile.default_content_setting_values.notifications": 1}}'),
        ], "chromeheadless")
        state["selenium_capabilities"] = capabilities
        state["notification_session"] = playwright_actions._set_chromium_notifications(
            tab.context, tab, preferences["notifications"])
        playwright_actions._attach_selenium_bridge(state, "chrome", f"127.0.0.1:{port}", driver_path)
        assert state["selenium_bridge"] is not None
        monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {"main": state})
        tab.goto(browser_policy_server)
        tab.evaluate("console.error('bridge-console-message')")
        playwright_actions.flush_bridge_logs(lambda rows: None, force=True)
        bridge = state["selenium_bridge"]
        assert any("bridge-console-message" in r["message"] for r in bridge.get_log("browser"))
        assert not any("bridge-console-message" in r["message"] for r in bridge.get_log("browser"))
        logs = state["selenium_bridge"].get_log("performance")
        events = [json.loads(entry["message"])["message"] for entry in logs]
        assert any(event["method"] == "Network.responseReceived" for event in events)
        assert tab.url == browser_policy_server + "/"
        assert tab.evaluate("navigator.permissions.query({name: 'notifications'}).then(p => p.state)") == "granted"
        state.update(browser=browser, context=tab.context, page=tab, network=[], capturing_network=False)
        monkeypatch.setattr(playwright_actions, "_state", lambda: state)
        drained = []
        get_log = state["selenium_bridge"].get_log

        def read_logs(name):
            drained.append(name)
            return get_log(name)

        monkeypatch.setattr(state["selenium_bridge"], "get_log", read_logs)
        for iteration in range(3):
            assert playwright_actions.capture_network_log([
                ("capture network log", "selenium action", "start"),
            ]) == "passed"
            tab.goto(browser_policy_server + f"/?capture={iteration}")
            assert playwright_actions.capture_network_log([
                ("capture network log", "selenium action", "stop"),
            ]) == "passed"
        assert drained == ["performance"] * 6
        assert tab.evaluate("navigator.permissions.query({name: 'notifications'}).then(p => p.state)") == "granted"
    finally:
        playwright_actions._close_selenium_bridge(state)
        browser.close()


def test_real_reused_bridge_drains_both_queues_between_steps(page, browser_policy_server, monkeypatch):
    """Measure the native queues, not just the Python wrapper's return values."""
    driver_path = shutil.which("chromedriver")
    if not driver_path:
        pytest.skip("A matching ChromeDriver is required for the compatibility bridge")
    port = playwright_actions._free_local_port()
    browser = page.context.browser.browser_type.launch(
        **_chrome_options(), headless=True, args=[f"--remote-debugging-port={port}"],
    )
    state = {"selenium_capabilities": {"goog:loggingPrefs": {"performance": "ALL"}}}
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {"main": state})
    reported = []
    monkeypatch.setattr(sequential_actions.CommonUtil, "ExecLog",
                        lambda _, msg, level, **kw: reported.append(msg) if level == 6 else None)
    try:
        tab = browser.new_page()
        playwright_actions._attach_selenium_bridge(state, "chrome", f"127.0.0.1:{port}", driver_path)
        driver = state["selenium_bridge"]
        assert driver is not None
        monkeypatch.setattr(sequential_actions.sr, "shared_variables", {
            "selenium_driver": driver, "zeuz_auto_teardown": False, "zeuz_collect_browser_log": "on",
        })
        tab.goto(browser_policy_server)
        tab.evaluate("document.cookie = 'login=retained'")
        for step in range(8):
            tab.evaluate("""async step => {
                for (let i = 0; i < 100; i++) console.error('case-' + step + '-' + i + ':' + 'x'.repeat(2048));
                await fetch('/step-' + step).then(r => r.text());
            }""", step)
            sequential_actions.write_browser_logs()
            # Bypass the bridge to detect retention deterministically across platforms.
            for kind in ("browser", "performance"):
                assert all(f"case-{step}-" not in row["message"] and f"/step-{step}" not in row["message"]
                           for row in type(driver).get_log(driver, kind))
        assert tab.evaluate("document.cookie") == "login=retained"
        console = [r["message"] for r in driver.get_log("browser") if "case-" in r["message"]]
        assert len(console) == 800
        assert console == [msg for msg in reported if "case-" in msg]
        events = [json.loads(row["message"])["message"] for row in driver.get_log("performance")]
        urls = [e["params"]["request"]["url"] for e in events if e["method"] == "Network.requestWillBeSent"]
        assert all(urls.count(f"{browser_policy_server}/step-{step}") == 1 for step in range(8))
    finally:
        playwright_actions._close_selenium_bridge(state)
        browser.close()


@pytest.mark.parametrize("level", ["ALL", "OFF", None])
def test_native_capture_drains_only_requested_webdriver_performance_logs(monkeypatch, level):
    calls = []
    state = {"context": SimpleNamespace(pages=[]), "network": [], "capturing_network": False,
             "selenium_bridge": SimpleNamespace(get_log=lambda name: calls.append(name))}
    if level is not None:
        state["selenium_capabilities"] = {"goog:loggingPrefs": {"performance": level}}
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    for command in ("start", "stop"):
        assert playwright_actions.capture_network_log([
            ("capture network log", "selenium action", command),
        ]) == "passed"
    assert calls == (["performance", "performance"] if level == "ALL" else [])


def test_notification_permission_failure_detaches_both_cdp_sessions():
    detached = []

    def fail_permission(*_args):
        raise RuntimeError("permission command failed")

    target = SimpleNamespace(send=lambda *_args: {"targetInfo": {"browserContextId": "context"}},
                             detach=lambda: detached.append("target"))
    permission = SimpleNamespace(send=fail_permission, detach=lambda: detached.append("permission"))
    context = SimpleNamespace(new_cdp_session=lambda _page: target,
                              browser=SimpleNamespace(new_browser_cdp_session=lambda: permission))
    with pytest.raises(RuntimeError, match="permission command failed"):
        playwright_actions._set_chromium_notifications(context, object(), 1)
    assert detached == ["target", "permission"]


def test_playwright_viewport_uses_runtime_size_or_selenium_default(monkeypatch):
    values = {"window_size_x": "", "window_size_y": ""}
    monkeypatch.setattr(
        playwright_actions.ConfigModule,
        "get_config_value",
        lambda _section, key: values[key],
    )

    assert playwright_actions._configured_viewport() == {"width": 1920, "height": 1080}

    values.update(window_size_x="1440", window_size_y="900")
    assert playwright_actions._configured_viewport() == {"width": 1440, "height": 900}


def test_network_capture_does_not_read_unfinished_response_body(monkeypatch):
    class Response:
        request = SimpleNamespace(timing={"responseEnd": -1})

        def body(self):
            raise AssertionError("unfinished response body must not be read")

    state = {
        "capturing_network": True,
        "network": [
            {
                "url": "https://example.com/events",
                "status": 200,
                "method": "GET",
                "mimeType": "text/event-stream",
                "type": "eventsource",
                "timestamp": 1,
                "_response": Response(),
            }
        ],
    }
    saved = {}
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    monkeypatch.setattr(
        playwright_actions.sr,
        "Set_Shared_Variables",
        lambda name, value: saved.__setitem__(name, value),
    )

    assert playwright_actions.capture_network_log(
        [
            ("capture network log", "playwright action", "stop"),
            ("include response body", "input parameter", "true"),
            ("save", "element parameter", "browser_network_log"),
        ]
    ) == "passed"
    assert saved["browser_network_log"][0]["body"] == "Unavailable"
    assert state["network"] == []


def test_cdp_capture_releases_sessions_on_start_and_stop_errors(monkeypatch):
    class Session:
        detached = False

        def on(self, *args):
            pass

        def remove_listener(self, *args):
            pass

        def send(self, method, params=None):
            if method == "Network.enable":
                raise RuntimeError("page closed during capture startup")

        def detach(self):
            self.detached = True

    session = Session()
    page = object()
    state = {
        "browser": SimpleNamespace(browser_type=SimpleNamespace(name="chromium")),
        "context": SimpleNamespace(pages=[page], new_cdp_session=lambda _: session),
        "network": [],
    }
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    # Bypass the standard action guard to assert both the exception and cleanup.
    with pytest.raises(RuntimeError, match="page closed"):
        playwright_actions.capture_network_log.__wrapped__([
            ("capture network log", "playwright action", "start"),
        ])
    assert session.detached
    assert state["capturing_network"] is False
    assert not state.get("network_sessions")

    session.detached = False
    state["network_sessions"] = {page: session}
    with pytest.raises(ValueError):
        playwright_actions.capture_network_log.__wrapped__([
            ("capture network log", "playwright action", "stop"),
            ("include status code", "input parameter", "invalid"),
        ])
    assert session.detached
    assert not state.get("network_sessions")


def test_cdp_capture_reuses_browser_without_retaining_network_objects(page, monkeypatch):
    from collections import Counter
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<html>Capture test</html>")

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(307 if self.path == "/redirect" else 201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            if self.path == "/redirect":
                self.send_header("Location", "/payload")
            self.end_headers()
            self.wfile.write(b'"' + b"x" * 65536 + b'"')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    context = page.context.browser.new_context()
    state = {
        "browser": context.browser, "context": context, "network": [],
        "capturing_network": False, "downloads": [],
    }
    saved = {}
    monkeypatch.setattr(playwright_actions, "_state", lambda: state)
    monkeypatch.setattr(playwright_actions._browser_state, "playwright_details", {"default": state})
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda k, v: saved.__setitem__(k, v))
    start = [("capture network log", "playwright action", "start")]
    stop = [
        ("capture network log", "playwright action", "stop"),
        ("include response body", "input parameter", "true"),
        ("include status code", "input parameter", "200-399"),
        ("include request method", "input parameter", "POST"),
        ("filter domain", "input parameter", "127.0.0.1,localhost"),
        ("save", "element parameter", "captured"),
    ]
    try:
        tab = context.new_page()
        playwright_actions._wire_page(state, tab)
        tab.goto(f"http://127.0.0.1:{server.server_port}")
        tab.evaluate("localStorage.setItem('login', 'retained')")
        tab.evaluate("""url => {
            const frame = document.createElement('iframe');
            frame.src = url;
            document.body.appendChild(frame);
        }""", f"http://localhost:{server.server_port}/frame")
        tab.frame_locator("iframe").locator("body").wait_for()
        child = tab.frames[1]

        def counts():
            objects = Counter(type(obj).__name__ for obj in tab._impl_obj._connection._objects.values())
            return {key: objects[key] for key in ("Request", "Response", "CDPSession")}

        baseline = counts()
        for _ in range(5):
            assert playwright_actions.capture_network_log(start) == "passed"
            tab.evaluate("""async () => {
                for (let i = 0; i < 50; i++) {
                    await (await fetch('/payload', {method: 'POST', body: 'p'.repeat(32768)})).text();
                }
                await (await fetch('/redirect', {method: 'POST'})).text();
                await (await fetch('/ignored')).text();
            }""")
            child.evaluate("async () => await (await fetch('/payload', {method: 'POST'})).text()")
            assert playwright_actions.capture_network_log(stop) == "passed"
            logs = saved["captured"]
            assert len(logs) == 53
            assert any("localhost" in item["url"] for item in logs)
            assert sum(item["status"] == 307 for item in logs) == 1
            assert all(item["body"] == '"' + "x" * 65536 + '"' for item in logs if item["status"] == 201)
            assert all(not key.startswith("_") for item in logs for key in item)
            assert state["network"] == []
            assert not state.get("network_sessions")
            assert not state.get("network_listeners")
            assert counts() == baseline

        # No capture listeners means requests made between tests stay unreported.
        tab.evaluate("async () => await (await fetch('/payload', {method: 'POST'})).text()")
        assert counts() == baseline

        # A skipped stop action or repeated start must also release the session.
        assert playwright_actions.capture_network_log(start) == "passed"
        assert playwright_actions.capture_network_log(start) == "passed"
        assert playwright_actions.cleanup_network_captures() == "passed"
        assert counts() == baseline
        assert not tab.is_closed()
        assert tab.evaluate("localStorage.getItem('login')") == "retained"
    finally:
        playwright_actions.cleanup_network_captures()
        context.close()
        server.shutdown()
        server.server_close()
        thread.join()


def test_testcase_exception_cleans_capture_on_action_worker(monkeypatch):
    from Framework import MainDriverApi

    detached_on = []
    session = SimpleNamespace(
        send=lambda *_: None,
        detach=lambda: detached_on.append(threading.get_ident()),
    )
    state = {"network": ["unfinished"], "network_sessions": {"page": session}}
    sequential_actions._run_action_with_timeout(
        lambda _: setattr(playwright_actions._browser_state, "playwright_details", {"default": state}), []
    )
    monkeypatch.setattr(MainDriverApi.CommonUtil, "Exception_Handler", lambda *_: None)
    monkeypatch.setattr(MainDriverApi.CommonUtil, "CreateJsonReport", lambda **_: None)
    monkeypatch.setattr(MainDriverApi.ConfigModule, "get_config_value", lambda *_: "")

    def fail_before_steps():
        raise RuntimeError("test failed before completing network capture")

    monkeypatch.setattr(MainDriverApi.CommonUtil, "clear_performance_metrics", fail_before_steps)
    assert MainDriverApi.run_test_case(
        "TEST-1", "capture cleanup test", "run", "unused.ini", {"title": "capture"},
        {}, False, "8.0.0",
    ) == "passed"
    assert len(detached_on) == 1
    assert detached_on[0] != threading.get_ident()
    assert state["network"] == []
    assert state["capturing_network"] is False


def test_playwright_visibility_accepts_zero_sized_container_with_visible_child():
    class Locator:
        def __init__(self, visible, descendants=0):
            self.visible = visible
            self.descendants = descendants

        def is_visible(self):
            return self.visible

        def locator(self, selector):
            assert selector == ":visible"
            return SimpleNamespace(count=lambda: self.descendants)

    assert LocateElement._playwright_is_visible(Locator(False, descendants=1))
    assert not LocateElement._playwright_is_visible(Locator(False))


def test_visible_disabled_element_is_located_and_its_live_value_saved(monkeypatch):
    element = SimpleNamespace(
        is_visible=lambda: True,
        is_enabled=lambda: False,
        locator=lambda _selector: SimpleNamespace(count=lambda: 0),
        get_attribute=lambda _name: None,
        evaluate=lambda _script: "user@example.test",
    )
    matches = SimpleNamespace(count=lambda: 1, nth=lambda _index: element)
    root = SimpleNamespace(locator=lambda _selector: matches)
    saved = {}

    def save(name, value, **_kwargs):
        saved[name] = value
        return "passed"

    monkeypatch.setattr(LocateElement.sr, "Set_Shared_Variables", save)
    monkeypatch.setattr(
        playwright_actions,
        "_element",
        lambda rows: LocateElement._playwright_get_element(rows, root, element_wait=0),
    )

    rows = [("id", "element parameter", "disabled")]
    assert LocateElement._playwright_get_element(rows, root, element_wait=0) is element
    assert playwright_actions.Save_Attribute([
        *rows,
        ("value", "save parameter", "user_email"),
    ]) == "passed"
    assert saved["user_email"] == "user@example.test"


def test_invalid_index_falls_back_only_for_one_visible_candidate(monkeypatch):
    warnings = []

    def root_with(elements):
        matches = SimpleNamespace(
            count=lambda: len(elements),
            nth=lambda index: elements[index],
        )
        return SimpleNamespace(locator=lambda _selector: matches)

    def candidate():
        return SimpleNamespace(
            is_visible=lambda: True,
            locator=lambda _selector: SimpleNamespace(count=lambda: 0),
        )

    monkeypatch.setattr(LocateElement.sr, "Set_Shared_Variables", lambda *_args: None)
    monkeypatch.setattr(
        LocateElement.CommonUtil,
        "ExecLog",
        lambda _module, message, level: warnings.append((message, level)),
    )
    rows = [
        ("class", "element parameter", "item"),
        ("index", "element parameter", "5"),
    ]
    only = candidate()

    assert LocateElement._playwright_get_element(
        rows, root_with([only]), element_wait=0
    ) is only
    assert warnings == [("Index 5 is invalid; returning the only visible element", 2)]
    assert LocateElement._playwright_get_element(
        rows, root_with([candidate(), candidate()]), element_wait=0
    ) == "zeuz_failed"


def test_text_filter_returns_only_matching_elements(monkeypatch):
    wanted = SimpleNamespace(text="Wanted")
    unwanted = SimpleNamespace(text="Other")
    monkeypatch.setattr(LocateElement, "_construct_query", lambda _rows: ("*", "css"))
    monkeypatch.setattr(
        LocateElement,
        "_get_xpath_or_css_element",
        lambda *_args: [wanted, unwanted],
    )
    monkeypatch.setattr(LocateElement.CommonUtil, "ExecLog", lambda *_args: None)

    assert LocateElement.text_filter(
        [
            ("tag", "element parameter", "div"),
            ("text", "element parameter", "Wanted"),
        ],
        "",
        0,
        True,
    ) == [wanted]


def test_uncapped_dom_and_teardown_use_browser_worker(monkeypatch):
    monkeypatch.setattr(sequential_actions, "_action_worker", None)
    monkeypatch.setattr(sequential_actions, "_get_action_timeout", lambda: 0)
    monkeypatch.setattr(sequential_actions, "load_testing", False)
    monkeypatch.setattr(sequential_actions.CommonUtil, "load_testing", False)
    monkeypatch.setattr(playwright_actions, "_publish_selenium_bridge", lambda _: None)
    calls = []

    def record(value):
        calls.append((value, threading.get_ident()))
        return value

    def setup(_):
        playwright_actions._browser_state.current_driver_id = "test"
        playwright_actions._browser_state.playwright_details = {"test": {
            "page": SimpleNamespace(evaluate=lambda _: record("dom")),
            "context": SimpleNamespace(close=lambda: record("context")),
            "browser": SimpleNamespace(close=lambda: record("browser")),
        }}
        return threading.get_ident()

    setup._zeuz_thread_affine = True
    owner = sequential_actions._run_action_with_timeout(setup, [])
    assert owner != threading.get_ident()
    assert sequential_actions._run_action_with_timeout(playwright_actions.get_dom, []) == "dom"
    assert sequential_actions._run_action_with_timeout(playwright_actions.Tear_Down_Selenium, []) == "passed"
    assert calls == [(name, owner) for name in ("dom", "context", "browser")]


@pytest.mark.parametrize("value", ["yes", "true", "ok", "1", "enable", "enabled"])
def test_legacy_locator_options(monkeypatch, value):
    monkeypatch.setattr(LocateElement, "_driver_type", lambda _: "selenium")
    monkeypatch.setattr(LocateElement, "_switch", lambda _: None)
    monkeypatch.setattr(LocateElement, "_construct_query", lambda *_: ("//div", "xpath"))
    seen = []
    monkeypatch.setattr(LocateElement, "_get_xpath_or_css_element",
                        lambda *args: seen.append(args[4]) or "zeuz_failed")
    monkeypatch.setattr(LocateElement, "text_filter", lambda *_: "filtered")
    driver = SimpleNamespace(find_elements=lambda *_: [])
    for option in ("allow hidden", "allow disable"):
        assert LocateElement.Get_Element([
            ("tag", "element parameter", "div"),
            (option, "optional parameter", value),
            ("text filter", "optional parameter", value),
        ], driver, element_wait=0) == "filtered"
        assert seen[-1] == option


@pytest.mark.parametrize("mode,wanted,actual,matched", [
    ("text", "Hello World", "Hello\xa0World", True),
    ("text", "Hello\xa0World", "Hello World", True),
    ("text", "Hello World", "prefix Hello\xa0World", False),
    ("*text", "Hello World", "prefix Hello\xa0World", True),
    ("*text", "hello World", "Hello\xa0World", False),
    ("**text", "hello world", "prefix HELLO\xa0WORLD", True),
    ("text", "Hello World", "Hello  World", False),
    ("text", "Hello World", "Hello\nWorld", False),
])
def test_text_filter_backend_parity(monkeypatch, mode, wanted, actual, matched):
    element = SimpleNamespace(text=actual, inner_text=lambda: actual)
    monkeypatch.setattr(LocateElement, "_construct_query", lambda *_: ("//div", "xpath"))
    monkeypatch.setattr(LocateElement, "_get_xpath_or_css_element", lambda *_: [element])
    def candidates(rows, *_args, **_kwargs):
        assert (mode, "element parameter", wanted) not in rows
        assert ("text", "parent parameter", "Parent") in rows
        return [element]
    monkeypatch.setattr(LocateElement, "_playwright_get_element", candidates)
    rows = [("tag", "element parameter", "div"),
            (mode, "element parameter", wanted), ("text", "parent parameter", "Parent")]
    for root in (None, object()):
        assert LocateElement.text_filter(rows, "", 0, True, playwright_root=root) == (
            [element] if matched else [])


@pytest.mark.parametrize("name", ["css", "css selector", "css_selector"])
def test_raw_css_locator_names(name):
    assert LocateElement._construct_query([
        (name, "element parameter", ".target"),
    ]) == (".target", "css")


def test_text_clicks_clears_and_types_with_delay(monkeypatch):
    events = []
    handle = SimpleNamespace(
        click=lambda **options: events.append(("click", options)),
        press=lambda key: events.append(key),
        evaluate=lambda _: "uncleared value",
        fill=lambda value: events.append(("fill", value)),
        type=lambda value, **options: events.append((value, options)),
        dispose=lambda: events.append("dispose"),
    )
    element = SimpleNamespace(
        get_attribute=lambda _name: "password",
        element_handle=lambda: handle,
    )
    monkeypatch.setattr(playwright_actions, "_element", lambda _rows: element)
    monkeypatch.setattr(playwright_actions.time, "sleep", lambda seconds: events.append(("sleep", seconds)))

    assert playwright_actions.Enter_Text_In_Text_Box([
        ("id", "element parameter", "password"),
        ("delay", "optional parameter", "0.05"),
        ("text", "playwright action", "secret"),
    ]) == "passed"
    typed = [event for char in "secret" for event in ((char, {}), ("sleep", 0.05))]
    assert events == [("click", {"timeout": 5000}), "ControlOrMeta+A", "Delete", ("fill", ""),
                      *typed, ("click", {"timeout": 5000}), "dispose"]


@pytest.mark.parametrize(
    "option",
    [
        ("clear", "optional parameter", "false"),
        ("append", "optional parameter", "true"),
    ],
)
def test_text_preserves_existing_value_when_requested(monkeypatch, option):
    events = []
    handle = SimpleNamespace(
        click=lambda **options: events.append(("click", options)),
        press=lambda key: events.append(key),
        type=lambda value, **options: events.append((value, options)),
        dispose=lambda: events.append("dispose"),
    )
    element = SimpleNamespace(
        get_attribute=lambda _name: "text",
        element_handle=lambda: handle,
    )
    monkeypatch.setattr(playwright_actions, "_element", lambda _rows: element)
    monkeypatch.setattr(playwright_actions, "_type_text",
                        lambda element, value, delay: element.type(value, delay=delay))

    assert playwright_actions.Enter_Text_In_Text_Box([
        ("id", "element parameter", "name"),
        option,
        ("text", "playwright action", "more"),
    ]) == "passed"
    assert events == [("click", {"timeout": 5000}), "ControlOrMeta+End",
                      ("more", {"delay": 0}), ("click", {"timeout": 5000}), "dispose"]


def test_attribute_list_stops_on_target_lookup_failure(monkeypatch):
    monkeypatch.setattr(playwright_actions, "_element",
                        lambda _rows, **kwargs: "zeuz_failed" if kwargs else object())
    extracted = []
    monkeypatch.setattr(playwright_actions, "_return_attribute",
                        lambda element, _attribute: extracted.append(element))
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_: "passed")
    assert playwright_actions.save_attribute_values_in_list([
        ("attributes", "target parameter", 'tag="button", return="text"'),
        ("save attribute values in list", "action", "values"),
    ]) == "zeuz_failed"
    assert extracted == []


@pytest.mark.parametrize("setting", ["zeuz_failed", "", "false", "TEST-OTHER"])
def test_diagnostics_only_touch_browser_when_enabled(monkeypatch, setting):
    monkeypatch.setattr(playwright_actions.CommonUtil, "current_tc_no", "TEST-DIAG")
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_, **__: setting)
    touched = []
    monkeypatch.setattr(playwright_actions, "get_page", lambda: touched.append("browser"))
    monkeypatch.setattr(playwright_actions, "_log", lambda *_: touched.append("log"))
    playwright_actions._diagnostic("test")
    assert touched == []


def test_diagnostic_failure_preserves_original_exception(monkeypatch):
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_, **__: "true")
    monkeypatch.setattr(playwright_actions, "get_page", lambda: None)
    original = ValueError("action error")
    captured = []
    monkeypatch.setattr(playwright_actions.CommonUtil, "Exception_Handler",
                        lambda info: captured.append(info[1]) or "zeuz_failed")

    def Click_Element(_data):
        raise original

    assert playwright_actions._action_guard(Click_Element)([]) == "zeuz_failed"
    assert captured == [original]


def test_file_inputs_work_through_text_and_locator_free_upload(monkeypatch, tmp_path):
    file_path = tmp_path / "upload.txt"
    file_path.write_text("content")
    text_uploads = []
    text_input = SimpleNamespace(
        get_attribute=lambda _name: "file",
        set_input_files=text_uploads.append,
    )
    monkeypatch.setattr(playwright_actions, "_element", lambda _rows: text_input)

    assert playwright_actions.Enter_Text_In_Text_Box([
        ("id", "element parameter", "file"),
        ("text", "playwright action", str(file_path)),
    ]) == "passed"
    assert text_uploads == [str(file_path)]

    upload_files = []
    upload_input = SimpleNamespace(set_input_files=upload_files.append)
    selectors = []
    page = SimpleNamespace(
        locator=lambda selector: selectors.append(selector)
        or SimpleNamespace(first=upload_input)
    )
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: page)
    monkeypatch.setattr(
        playwright_actions,
        "_element",
        lambda _rows: pytest.fail("locator-free upload must select the first file input"),
    )

    assert playwright_actions.upload_file([
        ("upload file", "playwright action", str(file_path)),
    ]) == "passed"
    assert selectors == ["input[type=file]"]
    assert upload_files == [str(file_path)]


def test_drag_and_drop_requires_both_locators(monkeypatch):
    errors = []
    monkeypatch.setattr(
        playwright_actions,
        "_fail",
        lambda message: errors.append(message) or "zeuz_failed",
    )
    monkeypatch.setattr(
        playwright_actions,
        "_element",
        lambda _rows: pytest.fail("missing locators must fail before lookup"),
    )

    assert playwright_actions.drag_and_drop([
        ("id", "dst element parameter", "target"),
    ]) == "zeuz_failed"
    assert playwright_actions.drag_and_drop([
        ("id", "src element parameter", "source"),
    ]) == "zeuz_failed"
    assert errors == [
        "Please provide a source element locator",
        "Please provide a destination element locator",
    ]


def test_drag_and_drop_optional_subfields_pass_step_validation():
    assert sequential_actions.common.verify_step_data([[
        ("id", "src element parameter", "source"),
        ("wait", "src optional parameter", "10"),
        ("id", "dst element parameter", "target"),
        ("wait", "dst optional parameter", "10"),
        ("drag and drop", "selenium action", ""),
    ]]) == "passed"


def test_drag_and_drop_uses_native_offset_and_shared_locator_options(monkeypatch):
    class Source:
        def drag_to(self, target, **options):
            dragged.append((target, options))

    class Target:
        def bounding_box(self):
            return {"width": 200, "height": 100}

    source, target = Source(), Target()
    located, dragged = [], []
    monkeypatch.setattr(
        playwright_actions,
        "_element",
        lambda rows: located.append(rows) or (source if len(located) == 1 else target),
    )

    assert playwright_actions.drag_and_drop([
        ("id", "src element parameter", "source"),
        ("text", "src child parameter", " Assets"),
        ("id", "dst element parameter", "target"),
        ("wait", "option", "2"),
        ("allow hidden", "optional option", "true"),
        ("destination offset", "optional parameter", "50,-100"),
    ]) == "passed"

    assert located == [
        [
            ("id", "element parameter", "source"),
            ("text", "child parameter", " Assets"),
            ("wait", "optional parameter", "2"),
            ("allow hidden", "optional parameter", "true"),
        ],
        [
            ("id", "element parameter", "target"),
            ("wait", "optional parameter", "2"),
            ("allow hidden", "optional parameter", "true"),
        ],
    ]
    assert dragged == [(target, {"target_position": {"x": 150, "y": 0}})]


@pytest.mark.parametrize("fail_hover", [False, True])
def test_drag_and_drop_delay_releases_mouse(monkeypatch, fail_hover):
    events = []
    source = SimpleNamespace(hover=lambda: events.append("source hover"))

    def hover(**options):
        events.append(("target hover", options))
        if fail_hover:
            raise RuntimeError("hover failed")

    target = SimpleNamespace(
        hover=hover,
        dispose=lambda: events.append("dispose target"),
    )
    target.element_handle = lambda: target
    elements = iter((source, target))
    page = SimpleNamespace(
        mouse=SimpleNamespace(
            down=lambda: events.append("mouse down"),
            up=lambda: events.append("mouse up"),
        ),
        wait_for_timeout=lambda milliseconds: events.append(("wait", milliseconds)),
    )
    monkeypatch.setattr(playwright_actions, "_element", lambda _rows: next(elements))
    monkeypatch.setattr(playwright_actions, "get_page", lambda: page)

    result = playwright_actions.drag_and_drop([
        ("id", "src element parameter", "source"),
        ("id", "dst element parameter", "target"),
        ("delay", "optional parameter", "0.25"),
    ])
    assert result == ("zeuz_failed" if fail_hover else "passed")
    expected = [
        "source hover",
        "mouse down",
        ("target hover", {}),
    ]
    if not fail_hover:
        expected.extend([("wait", 250), ("target hover", {})])
    expected.extend(["mouse up", "dispose target"])
    assert events == expected


def test_delayed_drag_keeps_original_destination_after_reordering(page, monkeypatch):
    tab = page.context.browser.new_page()
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_args: "passed")
    try:
        tab.set_content('''<style>div { width:100px; height:60px; }</style>
            <div id="source">source</div><section>
                <div class="target" id="first">first</div>
                <div class="target" id="second">second</div>
            </section><script>
                window.targets = [];
                let held = false;
                document.addEventListener('mousedown', () => { held = true; });
                document.addEventListener('mousemove', event => {
                    if (!held || !event.target.classList.contains('target')) return;
                    targets.push(event.target.id);
                    if (targets.length === 1)
                        event.target.parentElement.append(event.target);
                });
                document.addEventListener('mouseup', event => {
                    if (held) window.droppedOn = event.target.id;
                    held = false;
                });
            </script>''')
        assert playwright_actions.drag_and_drop([
            ("id", "src element parameter", "source"),
            ("class", "dst element parameter", "target"),
            ("index", "dst element parameter", "0"),
            ("delay", "optional parameter", "0.01"),
        ]) == "passed"
        assert tab.evaluate("targets") == ["first", "first"]
        assert tab.evaluate("droppedOn") == "first"
    finally:
        tab.close()


@pytest.mark.parametrize("browser_name, logging_key", [
    ("chrome", "goog:loggingPrefs"),
    ("microsoft edge chromium", "ms:loggingPrefs"),
])
def test_selenium_bridge_attach_publish_and_close(monkeypatch, browser_name, logging_key):
    from selenium import webdriver

    monkeypatch.setattr(
        playwright_actions.sr,
        "Test_Shared_Variables",
        lambda name: name == "dependency",
    )
    monkeypatch.setattr(
        playwright_actions.sr,
        "Get_Shared_Variables",
        lambda name, **_: {"Browser": "Chrome"} if name == "dependency" else "zeuz_failed",
    )
    from Framework.Built_In_Automation.Web.Selenium import (
        BuiltInFunctions as selenium_actions,
    )

    bridge = SimpleNamespace(quit=lambda: setattr(bridge, "closed", True))
    captured = {}
    monkeypatch.setattr(
        webdriver,
        "Chrome",
        lambda **kwargs: captured.update(kwargs) or bridge,
    )
    monkeypatch.setattr(webdriver, "Edge", lambda **kwargs: captured.update(kwargs) or bridge)
    monkeypatch.setattr(selenium_actions, "selenium_driver", None)
    monkeypatch.setattr(
        playwright_actions.sr,
        "Set_Shared_Variables",
        lambda name, value, **_: captured.__setitem__(name, value),
    )
    monkeypatch.setattr(
        playwright_actions.sr,
        "Remove_From_Shared_Variables",
        lambda name: captured.pop(name, None),
    )
    state = {"selenium_capabilities": {logging_key: {"performance": "ALL"}}}

    playwright_actions._attach_selenium_bridge(
        state, browser_name, "127.0.0.1:32123", "/tmp/chromedriver"
    )
    playwright_actions._publish_selenium_bridge(state["selenium_bridge"])

    assert state["selenium_bridge"] is bridge
    assert captured["options"].debugger_address == "127.0.0.1:32123"
    assert captured["options"].to_capabilities()[logging_key] == {"performance": "ALL"}
    if browser_name == "chrome":
        assert captured["service"].path == "/tmp/chromedriver"
    else:
        assert captured["service"] is None
    assert captured["selenium_driver"] is bridge
    assert selenium_actions.selenium_driver is bridge

    playwright_actions._close_selenium_bridge(state)
    assert bridge.closed is True
    assert "selenium_bridge" not in state


@pytest.fixture(scope="module")
def page():
    if not os.environ.get("CHROME_BIN") and not shutil.which("google-chrome"):
        pytest.skip("System Chrome is unavailable")
    from playwright.sync_api import sync_playwright

    manager = sync_playwright().start()
    try:
        browser = manager.chromium.launch(**_chrome_options(), headless=True)
    except Exception as error:
        manager.stop()
        if os.environ.get("CHROME_BIN"):
            raise
        pytest.skip(f"System Chrome cannot launch: {error}")
    page = browser.new_page()
    page.set_content("""
        <section data-zone="MainArea"><div class="Card Alpha"><button id="SAVE-One">Save now</button></div></section>
        <ul><li class="item">one</li><li class="item">two</li><li class="item">three</li></ul>
        <button id="disabled" disabled>Disabled</button><button id="hidden" hidden>Hidden</button>
        <span id="zero-height" style="display:block;height:0"><span>Visible child</span></span>
        <x-host></x-host>
        <iframe srcdoc="<button id='inside'>Inside</button>"></iframe>
        <script>
          const root = document.querySelector('x-host').attachShadow({mode: 'open'});
          root.innerHTML = '<span class="shadow-target">shadow</span>';
        </script>
    """)
    yield page
    browser.close()
    manager.stop()


@pytest.mark.parametrize(
    "rows, expected",
    [
        ([("id", "element parameter", "SAVE-One")], "Save now"),
        ([("*id", "element parameter", "SAVE")], "Save now"),
        ([("**id", "element parameter", "save-one")], "Save now"),
        ([("text", "element parameter", "Save now")], "Save now"),
        ([("css selector", "element parameter", "#SAVE-One")], "Save now"),
        ([("xpath", "element parameter", "//button[@id='SAVE-One']")], "Save now"),
        (
            [
                ("class", "element parameter", "item"),
                ("index", "element parameter", "-1"),
            ],
            "three",
        ),
        (
            [
                ("data-zone", "parent parameter", "MainArea"),
                ("tag", "element parameter", "button"),
            ],
            "Save now",
        ),
        (
            [
                ("class", "child parameter", "Card Alpha"),
                ("tag", "element parameter", "section"),
            ],
            "Save now",
        ),
    ],
)
def test_locator_grammar(page, rows, expected):
    element = LocateElement.Get_Element(rows, page, element_wait=0.5)
    assert element.inner_text() == expected


def test_wait_disable_skips_absent_class_xpath_and_rechecks_each_poll(page, monkeypatch):
    from playwright.sync_api import Locator

    rows = [
        ("type", "parent parameter", "spinner"),
        ("*class", "element parameter", "fadeIn"),
        ("wait disable", "action", "60"),
    ]
    counts = []
    original = Locator.count

    def count(locator):
        counts.append(str(locator))
        return original(locator)

    monkeypatch.setattr(Locator, "count", count)
    target = page.context.browser.new_page()
    try:
        target.set_content('<div type="spinner"></div>')
        assert LocateElement.Get_Element(rows, target, element_wait=0.12) == "zeuz_failed"
        assert counts
        assert not any("xpath=" in selector for selector in counts)

        target.evaluate("""() => {
            setTimeout(() => document.querySelector('div').innerHTML =
                '<span class="ng-fadeIn">Loading</span>', 80)
        }""")
        found = LocateElement.Get_Element(rows, target, element_wait=1)
        assert found.inner_text() == "Loading"
        assert any("xpath=" in selector for selector in counts)
        target.set_content('<span class="ng-fadeIn">Wrong parent</span>'
                           '<div type="spinner"><span class="ng-fadeIn" hidden>Hidden</span></div>')
        assert LocateElement.Get_Element(rows, target, element_wait=0) == "zeuz_failed"
        hidden = rows + [("allow hidden", "optional option", "yes")]
        assert LocateElement.Get_Element(hidden, target, element_wait=0).text_content() == "Hidden"
        target.locator('div').evaluate("""el => {
            el.insertAdjacentHTML('beforeend', '<span class="fadeIn">Visible</span>')
        }""")
        assert LocateElement.Get_Element(rows, target, element_wait=0).inner_text() == "Visible"
    finally:
        target.close()


def test_wait_disable_retains_login_and_page_state(page, browser_policy_server, monkeypatch):
    from Framework.Built_In_Automation.Sequential_Actions import common_functions

    tab = page.context.browser.new_page()
    monkeypatch.setattr(common_functions.sr, "shared_variables", {
        "common_driver": tab, "zeuz_auto_teardown": False,
    })
    try:
        tab.goto(browser_policy_server)
        tab.evaluate("""() => {
            document.cookie = "login=retained"
            localStorage.setItem("account", "test")
            document.body.innerHTML = '<div class="loader">Loading</div>'
            setTimeout(() => document.querySelector('.loader').remove(), 250)
        }""")
        rows = [("class", "element parameter", "loader"), ("wait disable", "action", "5")]
        assert common_functions.Wait_For_Element(rows) == "passed"
        assert tab.locator(".loader").count() == 0
        assert tab.evaluate("document.cookie") == "login=retained"
        assert tab.evaluate("localStorage.account") == "test"
    finally:
        tab.close()


def test_wait_disable_probe_error_retries_original_locator(page, monkeypatch):
    from playwright.sync_api import Error, Locator

    original = Locator.count
    failed = []

    def count(locator):
        if "css:light=" in str(locator):
            failed.append(locator)
            raise Error("Probe unavailable")
        return original(locator)

    monkeypatch.setattr(Locator, "count", count)
    rows = [("class", "element parameter", "item"), ("wait disable", "action", "1")]
    assert LocateElement.Get_Element(rows, page, element_wait=0).inner_text() == "one"
    assert len(failed) == 1


@pytest.mark.parametrize("selector,value", [
    ("xpath", "//button[@id='SAVE-One']"), ("css", "#SAVE-One"),
])
def test_wait_disable_raw_selector_overrides_missing_class(page, selector, value):
    rows = [
        ("*class", "element parameter", "absent"),
        (selector, "optional parameter", value),
        ("wait disable", "action", "1"),
    ]
    assert LocateElement.Get_Element(rows, page, element_wait=0).inner_text() == "Save now"


@pytest.mark.parametrize("index,expected,checks", [
    (None, "one", 1), ("1", "two", 2), ("-1", "three", 3), ("4", None, 3),
])
def test_playwright_stops_at_requested_visible_match(page, monkeypatch, index, expected, checks):
    seen = []
    visible = LocateElement._playwright_is_visible

    def check(candidate):
        seen.append(candidate)
        return visible(candidate)

    monkeypatch.setattr(LocateElement, "_playwright_is_visible", check)
    rows = [("class", "element parameter", "item")]
    if index is not None:
        rows.append(("index", "element parameter", index))
    result = LocateElement.Get_Element(rows, page, element_wait=0)
    assert len(seen) == checks
    if expected is None:
        assert result == "zeuz_failed"
    else:
        assert result.inner_text() == expected
    all_items = LocateElement.Get_Element(rows, page, element_wait=0, return_all_elements=True)
    assert [item.inner_text() for item in all_items] == ["one", "two", "three"]


@pytest.mark.parametrize("parameter_type", ["optional parameter", "optional option"])
@pytest.mark.parametrize("locator_name,base_selector", [
    ("xpath", '//input[@type="PLACEHOLDER"]'),
    ("css", 'input[type="PLACEHOLDER"]'),
    ("css selector", 'input[type="PLACEHOLDER"]'),
    ("css_selector", 'input[type="PLACEHOLDER"]'),
])
def test_optional_raw_locators_from_reusable_variables(
    page, monkeypatch, parameter_type, locator_name, base_selector
):
    monkeypatch.setattr(LocateElement.sr, "shared_variables", {
        "zeuz_enable_variable_logging": "False",
    })
    code = (
        f"base_selector = {base_selector!r}\n"
        "email_selector = base_selector.replace('PLACEHOLDER', 'email')"
    )
    assert sequential_actions.common.execute_python_code([
        ("execute python code", "action", code),
    ]) == "passed"
    tab = page.context.browser.new_page()
    try:
        tab.set_content('<input id="email" type="email"><input id="password" type="password">')
        for expression in (
            "%|email_selector|%",
            "%|base_selector.replace('PLACEHOLDER', 'email')|%",
        ):
            rows = sequential_actions.common.shared_variable_to_value([
                (locator_name, parameter_type, expression),
            ])
            expected_selector = base_selector.replace("PLACEHOLDER", "email")
            assert LocateElement._construct_query(rows)[0] == expected_selector
            element = LocateElement.Get_Element(rows, tab, element_wait=0.2)
            assert element.get_attribute("id") == "email"
    finally:
        tab.close()


def test_text_filter_fallback_preserves_normal_lookup(page, monkeypatch):
    saved = {}
    monkeypatch.setattr(LocateElement.sr, "Set_Shared_Variables", lambda key, value: saved.__setitem__(key, value))
    test_page = page.context.browser.new_page()
    try:
        test_page.set_content('''
            <section><button id="nbsp">Hello&nbsp;World</button>
            <button id="exact">Hello World</button>
            <button id="partial">prefix HELLO&nbsp;WORLD suffix</button>
            <button id="hidden-text" hidden>Hello&nbsp;World</button></section>
        ''')
        option = ("text filter", "optional parameter", "enabled")
        text = ("text", "element parameter", "Hello World")
        def locate(rows, **kwargs):
            return LocateElement.Get_Element(rows, test_page, element_wait=0, **kwargs)

        # A successful exact lookup must not broaden to include the NBSP candidate.
        assert locate([("tag", "element parameter", "button"), text, option]).get_attribute("id") == "exact"
        rows = [("id", "element parameter", "nbsp"), text]
        assert locate(rows) == "zeuz_failed"
        assert locate(rows + [option]).get_attribute("id") == "nbsp"
        # Selenium returns an empty list directly, without invoking its fallback.
        assert locate(rows + [option], return_all_elements=True) == []
        assert locate([("id", "element parameter", "partial"), text, option]) == "zeuz_failed"
        assert locate([("id", "element parameter", "partial"),
                       ("**text", "element parameter", "hello world"), option]).get_attribute("id") == "partial"
        # Raw CSS takes precedence over text in the normal Selenium query.
        assert locate([("css", "element parameter", "#partial"), text, option]).get_attribute("id") == "partial"
        for value in ("1", "enable", "enabled"):
            assert locate([("id", "element parameter", "hidden-text"), text, option,
                           ("allow hidden", "optional parameter", value)]).get_attribute("id") == "hidden-text"
        test_page.set_content('<div><button id="first">Hello&nbsp;World</button>'
                              '<button id="second">Hello&nbsp;World</button></div>')
        indexed = [("tag", "element parameter", "button"), text, option,
                   ("index", "element parameter", "-1"), ("chosen", "save parameter", "")]
        assert locate(indexed).get_attribute("id") == "second"
        assert saved["chosen"].get_attribute("id") == "second"
    finally:
        test_page.close()


def test_js_click_selects_widget_that_requires_mouse_down_and_up(page, monkeypatch):
    tab = page.context.browser.new_page()
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_: "passed")
    try:
        tab.set_content('''
            <div id="grid"><button id="row">Conversation</button></div>
            <div id="details" hidden>Selected conversation</div>
            <script>
                let down = false, up = false;
                grid.addEventListener('mousedown', e => down = e.buttons === 1 && e.view === window);
                grid.addEventListener('mouseup', () => up = down);
                grid.addEventListener('click', () => details.hidden = !(down && up));
            </script>
        ''')
        assert playwright_actions.Click_Element([
            ("id", "element parameter", "row"),
            ("use js", "optional parameter", "yes"),
            ("click", "action", "click"),
        ]) == "passed"
        assert tab.locator('#details').is_visible()
    finally:
        tab.close()


def test_diagnostics_capture_clicks_focus_and_lengths_without_values(page, monkeypatch):
    tab = page.context.browser.new_page()
    tab.set_default_timeout(200)
    logs = []
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions, "_log", lambda message, *_: logs.append(message))
    monkeypatch.setattr(playwright_actions.CommonUtil, "current_tc_no", "TEST-DIAG")
    monkeypatch.setattr(playwright_actions.CommonUtil, "current_step_id", 1234)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables",
                        lambda name, **_: "TEST-OTHER, TEST-DIAG" if name == "zeuz_playwright_diagnostics" else 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_: "passed")
    try:
        tab.set_content('''
            <button id="target" style="position:absolute;left:8px;top:8px;width:100px;height:30px">Edit</button>
            <div id="cover" style="position:absolute;left:8px;top:8px;width:100px;height:30px">Cover</div>
            <input id="text" style="margin-top:100px">
            <input type="password" value="do-not-log-password">
            <input type="checkbox" id="selected" checked>
            <div role="dialog" id="overlay">Dialog</div>
            <iframe style="position:absolute;left:8px;top:200px;width:200px;height:100px"
                    srcdoc="<button id='inside'>Inside</button>"></iframe>
            <div id="frame-cover" style="position:absolute;left:8px;top:200px;width:210px;height:110px"></div>
        ''')
        click = [("id", "element parameter", "target"), ("click", "action", "click")]
        assert playwright_actions.Click_Element(click + [("use js", "optional parameter", "true")]) == "passed"
        before = json.loads(logs[0].removeprefix("PW_DIAGNOSTIC "))
        assert before["case"] == "TEST-DIAG" and before["step_id"] == 1234
        assert before["target"]["target"]["id"] == "target"
        assert before["target"]["hit_at_center"]["id"] == "cover"
        assert any(overlay["id"] == "overlay" for overlay in before["frames"][0]["overlays"])
        assert len(before["frames"]) == 2
        after = json.loads(logs[-1].removeprefix("PW_DIAGNOSTIC "))
        assert any(event["type"] == "click" and event["target"]["id"] == "target"
                   for event in after["frames"][0]["events"])
        playwright_actions._diagnostic("iframe.target", tab.frame_locator('iframe').locator('#inside'))
        iframe = json.loads(logs[-1].removeprefix("PW_DIAGNOSTIC "))
        assert iframe["target"]["hit_at_center"]["id"] == "inside"
        assert iframe["main_hit_at_center"]["id"] == "frame-cover"
        assert iframe["main_rect"]["y"] > iframe["target"]["rect"]["y"]
        tab.locator('#cover').evaluate("el => el.remove()")
        tab.locator('#target').evaluate("""el => el.addEventListener('dblclick', () => {
            el.setAttribute('aria-selected', 'true');
            document.querySelector('#selected').checked = false;
        })""")
        assert playwright_actions.Double_Click_Element([
            ("id", "element parameter", "target"), ("double click", "action", "double click"),
        ]) == "passed"
        before_double = json.loads(logs[-2].removeprefix("PW_DIAGNOSTIC "))
        assert before_double["stage"] == "double_click.target"
        assert next(control for control in before_double["frames"][0]["controls"]
                    if control["id"] == "selected")["checked"] is True
        after_double = json.loads(logs[-1].removeprefix("PW_DIAGNOSTIC "))
        assert after_double["stage"] == "Double_Click_Element.after"
        double_event = next(event for event in after_double["frames"][0]["events"]
                            if event["type"] == "dblclick")
        assert double_event["detail"] == 2 and double_event["trusted"] is True
        assert after_double["frames"][0]["active"]["aria-selected"] == "true"
        assert next(control for control in after_double["frames"][0]["controls"]
                    if control["id"] == "selected")["checked"] is False
        assert playwright_actions.Enter_Text_In_Text_Box([
            ("id", "element parameter", "text"), ("text", "action", "do-not-log-input"),
        ]) == "passed"
        after = json.loads(logs[-1].removeprefix("PW_DIAGNOSTIC "))
        assert after["frames"][0]["active"]["id"] == "text"
        assert after["frames"][0]["active"]["value_length"] == len("do-not-log-input")
        assert any(event["type"] == "input" for event in after["frames"][0]["events"])
        tab.locator('#text').evaluate("el => { for(let i=0; i<40; i++) el.dispatchEvent(new Event('input', {bubbles:true})); }")
        playwright_actions._diagnostic("bounded")
        assert len(json.loads(logs[-1].removeprefix("PW_DIAGNOSTIC "))["frames"][0]["events"]) == 30
        assert "do-not-log-input" not in "\n".join(logs)
        assert "do-not-log-password" not in "\n".join(logs)
        tab.locator('#target').evaluate("el => el.disabled = true")
        assert playwright_actions.Click_Element(click) == "zeuz_failed"
        assert json.loads(logs[-1].removeprefix("PW_DIAGNOSTIC "))["stage"] == "Click_Element.error"

        def broken_log(*_):
            raise OSError("diagnostic log unavailable")

        monkeypatch.setattr(playwright_actions, "_log", broken_log)
        assert playwright_actions.Click_Element(click + [("use js", "optional parameter", "true")]) == "passed"
    finally:
        tab.close()


def test_click_recovers_from_parent_header_covering_iframe_checkbox(page, monkeypatch):
    tab = page.context.browser.new_page(viewport={"width": 1920, "height": 1080})
    tab.set_default_timeout(250)
    logs = []
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab.frame_locator('iframe'))
    monkeypatch.setattr(playwright_actions, "_log", lambda message, *_: logs.append(message))
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_: "passed")
    try:
        tab.set_content('''
            <style>body{margin:0}header{position:fixed;top:0;height:100px;width:100%;
                background:gray;z-index:10}iframe{position:fixed;top:0;width:1000px;height:463px;border:0}</style>
            <header>Navigation</header>
            <iframe sandbox="allow-scripts" srcdoc="<style>body{margin:0}
                #queue{position:absolute;top:0}#choice{position:absolute;top:83px}</style>
                <button id='queue'>Queue</button>
                <label id='choice'><input id='check' type='checkbox'>agents</label>"></iframe>
            <div style="height:1500px"></div>
        ''')
        assert playwright_actions.scroll_to_element([
            ("id", "element parameter", "queue"), ("scroll to element", "action", "scroll"),
        ]) == "passed"
        frame = tab.frame_locator('iframe')
        box = frame.locator('#choice').bounding_box()
        assert tab.evaluate("box => document.elementFromPoint(box.x + box.width/2, box.y + box.height/2).tagName", box) == "HEADER"
        assert playwright_actions.Click_Element([
            ("id", "element parameter", "choice"), ("click", "action", "click"),
        ]) == "passed"
        assert frame.locator('#check').is_checked()
        assert any('JavaScript' in message for message in logs)
    finally:
        tab.close()


@pytest.mark.parametrize("reason,visible,enabled,offset", [
    ("element is not stable", True, True, False),
    ("element is outside of the viewport", True, True, True),
    ("intercepts pointer events", False, True, False),
    ("intercepts pointer events", True, False, False),
    ("intercepts pointer events", True, True, True),
])
def test_click_fallback_preserves_other_failures(monkeypatch, reason, visible, enabled, offset):
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    error = PlaywrightTimeoutError(reason)
    captured, scripts = [], []

    def fail_click(**_):
        raise error

    element = SimpleNamespace(click=fail_click, is_visible=lambda: visible,
                              is_enabled=lambda: enabled,
                              bounding_box=lambda: {"width": 100, "height": 20},
                              evaluate=lambda script: scripts.append(script))
    monkeypatch.setattr(playwright_actions, "_element", lambda _: element)
    monkeypatch.setattr(playwright_actions, "_diagnostic", lambda *_: None)
    monkeypatch.setattr(playwright_actions.CommonUtil, "Exception_Handler",
                        lambda info: captured.append(info[1]) or "zeuz_failed")
    rows = [("click", "action", "click")]
    if offset:
        rows.append(("offset", "optional parameter", "0,0"))
    assert playwright_actions.Click_Element(rows) == "zeuz_failed"
    assert captured == [error]
    assert scripts == []


@pytest.mark.parametrize("fixed,child_scroll_noop", [(False, False), (False, True), (True, True)])
def test_click_recenters_offscreen_iframe_target_and_retries_once(page, monkeypatch, fixed, child_scroll_noop):
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    tab = page.context.browser.new_page(viewport={"width": 1920, "height": 1080})
    tab.set_default_timeout(250)
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    logs = []
    monkeypatch.setattr(playwright_actions, "_log", lambda message, *_: logs.append(message))
    try:
        tab.set_content('''
            <style>body{margin:0}header{position:fixed;top:0;height:100px;width:100%;
                background:gray;z-index:10}iframe{margin-top:200px;width:1000px;height:463px;border:0}</style>
            <header>Navigation</header>
            <iframe sandbox="allow-scripts" srcdoc="<style>body{margin:0}
                #choice{position:absolute;top:83px}</style>
                <label id='choice'><input id='check' type='checkbox'>Y</label>"></iframe>
            <div style="height:1500px"></div>
        ''')
        if fixed:
            tab.locator('iframe').evaluate("el => el.style.cssText += ';position:fixed;top:-400px'")
        else:
            tab.evaluate('scrollTo(0, 395)')
        frame = tab.frame_locator('iframe')
        target = frame.locator('#choice')
        assert target.bounding_box()['y'] < 0
        target.evaluate("el => el.addEventListener('click', e => window.clickTrusted = e.isTrusted)")
        if child_scroll_noop:
            # Model the deployed iframe: its scrollIntoView leaves the parent still scrolled.
            target.evaluate("el => el.scrollIntoView = () => {}")
        native_click = target.click
        attempts = []

        def click(**options):
            attempts.append(options)
            if not fixed and len(attempts) == 1:
                # Reproduce the deployed browser's failed automatic scroll. The
                # recovery scroll and subsequent click use the real browser.
                raise PlaywrightTimeoutError('element is outside of the viewport')
            if not fixed:
                assert target.bounding_box()['y'] >= 100
            return native_click(**options)

        monkeypatch.setattr(target, 'click', click)
        monkeypatch.setattr(playwright_actions, '_element', lambda _: target)
        result = playwright_actions.Click_Element([('click', 'action', 'click')])
        assert len(attempts) == 2
        assert result == ('zeuz_failed' if fixed else 'passed')
        assert frame.locator('#check').is_checked() == (not fixed)
        if not fixed:
            box = target.bounding_box()
            assert box['y'] >= 100
            assert target.evaluate('() => window.clickTrusted') is True
        assert not any('using JavaScript' in message for message in logs)
    finally:
        tab.close()


def test_save_value_uses_live_property_or_attribute(page, monkeypatch):
    tab = page.context.browser.new_page()
    saved = {}
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables",
                        lambda name, value: saved.__setitem__(name, value) or "passed")
    try:
        tab.set_content('''
            <span id="theme" aria-label="Select a theme">Select a theme</span>
            <span id="attribute" value="custom">Custom</span>
            <input id="input" value="initial">
            <textarea id="textarea">initial</textarea>
            <select id="select"><option value="initial">Initial</option>
                <option value="selected">Selected</option></select>
        ''')
        tab.locator('#input').fill('')
        tab.locator('#textarea').fill('edited')
        tab.locator('#select').select_option('selected')
        for target, expected in [('theme', None), ('attribute', 'custom'),
                                 ('input', ''), ('textarea', 'edited'), ('select', 'selected')]:
            assert playwright_actions.Save_Attribute([
                ("id", "element parameter", target),
                ("value", "save parameter", "value"),
            ]) == "passed"
            assert saved['value'] == expected
    finally:
        tab.close()


@pytest.mark.parametrize("append", [False, True])
def test_text_continues_when_focused_frame_input_is_outside_viewport(page, monkeypatch, append):
    tab = page.context.browser.new_page()
    tab.set_default_timeout(200)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_: "passed")
    try:
        tab.set_content('''<iframe style="position:fixed;top:-200px;height:300px"
            srcdoc="<input id='search' value='old'>"></iframe>''')
        frame = tab.frames[1]
        monkeypatch.setattr(playwright_actions, "get_driver", lambda: frame)
        field = frame.locator('#search')
        field.focus()
        assert field.bounding_box()['y'] < 0
        assert field.evaluate('el => el === document.activeElement')
        assert playwright_actions.Enter_Text_In_Text_Box([
            ("id", "element parameter", "search"),
            ("allow hidden", "optional parameter", "yes"),
            ("append", "optional parameter", str(append).lower()),
            ("text", "action", "agents"),
        ]) == "passed"
        assert field.input_value() == ('oldagents' if append else 'agents')
    finally:
        tab.close()


def test_text_reacquires_input_replaced_during_initial_click(page, monkeypatch):
    tab = page.context.browser.new_page()
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    try:
        tab.set_content('''<input id="search" value="old value">
            <div id="overlay" style="position:fixed;inset:0;background:white;z-index:10"></div>
            <script>window.typed = [];
                document.addEventListener('input', event => {
                    if (event.data) typed.push(event.data);
                });
            </script>''')
        field = tab.locator('#search')
        pin = field.element_handle
        handles = []

        def acquire():
            handle = pin()
            handles.append(handle)
            if len(handles) == 1:
                tab.evaluate('''setTimeout(() => {
                    const input = document.querySelector('#search');
                    input.replaceWith(input.cloneNode(true));
                    document.querySelector('#overlay').remove();
                }, 50)''')
            return handle

        monkeypatch.setattr(field, "element_handle", acquire)
        monkeypatch.setattr(playwright_actions, "_element", lambda _rows: field)
        monkeypatch.setattr(playwright_actions, "_diagnostic", lambda *_args: None)
        value = "Automation Genesys Testing"
        assert playwright_actions.Enter_Text_In_Text_Box([
            ("id", "element parameter", "search"), ("text", "selenium action", value),
        ]) == "passed"
        assert len(handles) == 2
        assert field.input_value() == value
        assert tab.evaluate("typed.join('')") == value
    finally:
        tab.close()


@pytest.mark.parametrize("connected", [False, True])
def test_text_click_retry_is_bounded_and_preserves_other_errors(monkeypatch, connected):
    from playwright.sync_api import Error as PlaywrightError

    acquired, disposed = [], []

    def fail_click(**_kwargs):
        raise PlaywrightError("click failed")

    def acquire():
        number = len(acquired)
        acquired.append(number)
        return SimpleNamespace(click=fail_click, evaluate=lambda _script: connected,
                               dispose=lambda: disposed.append(number))

    element = SimpleNamespace(get_attribute=lambda _name: "text", element_handle=acquire)
    monkeypatch.setattr(playwright_actions, "_element", lambda _rows: element)
    monkeypatch.setattr(playwright_actions, "_diagnostic", lambda *_args: None)
    monkeypatch.setattr(playwright_actions, "_type_text", lambda *_args, **_kwargs: pytest.fail("typing must not start"))
    assert playwright_actions.Enter_Text_In_Text_Box([("text", "selenium action", "value")]) == "zeuz_failed"
    assert acquired == disposed == ([0] if connected else [0, 1])


def test_text_survives_changing_classes_and_dismisses_dropdown(page, monkeypatch):
    tab = page.context.browser.new_page()
    tab.set_default_timeout(1000)
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_: "passed")
    try:
        tab.set_content('''
            <button id="toggle" onclick="panel.hidden=!panel.hidden">Dropdown</button>
            <div id="panel" hidden>Incomplete</div>
            <textarea id="text" class="ng-pristine"
                onclick="this.className='ng-touched'"
                oninput="this.className='ng-dirty';panel.hidden=false">old value</textarea>
            <script>
                window.keys = [];
                document.addEventListener('keydown', e => keys.push(e.key));
                document.addEventListener('click', e => {
                    if (e.target.id !== 'toggle') panel.hidden = true;
                });
            </script>
        ''')
        tab.locator('#toggle').click()
        assert playwright_actions.Enter_Text_In_Text_Box([
            ("class", "element parameter", "ng-pristine"),
            ("text", "action", "new"),
        ]) == "passed"
        assert tab.locator('#text').input_value() == "new"
        assert 'Delete' in tab.evaluate('keys')
        assert tab.evaluate('keys')[-3:] == ['n', 'e', 'w']
        assert not tab.locator('#panel').is_visible()
        tab.locator('#toggle').click()
        assert tab.locator('#panel').is_visible()
        for option in [("append", "optional parameter", "true"),
                       ("clear", "optional parameter", "false")]:
            tab.locator('#text').fill('first\nlast')
            assert playwright_actions.Enter_Text_In_Text_Box([
                ("id", "element parameter", "text"),
                ("text", "action", " more"), option,
            ]) == "passed"
            assert tab.locator('#text').input_value() == 'first\nlast more'
    finally:
        tab.close()


@pytest.mark.parametrize("in_frame,shift,tag", [
    (False, False, "textarea"), (True, False, "textarea"),
    (False, True, "textarea"), (False, False, "input"),
])
def test_batched_text_preserves_native_keyboard_events(page, in_frame, shift, tag):
    tab = page.context.browser.new_page()
    try:
        tab.set_content(f'<{tag} id="field"></{tag}><button id="other">Other</button>'
                        f'<iframe srcdoc="<{tag} id=field></{tag}>"></iframe>')
        frame = tab.frames[1] if in_frame else tab.main_frame
        field = frame.locator('#field')
        frame.evaluate('''() => {
            window.events = [];
            const field = document.querySelector('#field');
            field.addEventListener('keydown', e => { if (e.key.toLowerCase() === 'x') e.preventDefault(); });
            for (const type of ['keydown', 'keypress', 'beforeinput', 'input', 'keyup'])
                field.addEventListener(type, e => events.push([
                    type, e.key, e.code, e.inputType, e.data, e.isTrusted,
                    e.shiftKey, e.ctrlKey, e.repeat
                ]));
        }''')
        value = 'aAx9!+;é🙂\n中\t'
        outcomes = []
        for batched in (False, True):
            field.fill('')
            if tag == "input":
                field.fill('seed')
                tab.locator('#other').click()
            if shift:
                tab.keyboard.down('Shift')
            frame.evaluate('events = []')
            if batched:
                handle = field.element_handle()
                try:
                    playwright_actions._type_text(handle, value)
                finally:
                    handle.dispose()
            else:
                field.type(value)
            outcomes.append((field.input_value(), frame.evaluate('events')))
            if shift:
                tab.keyboard.up('Shift')
        assert outcomes[0] == outcomes[1]
        assert all(event[5] for event in outcomes[1][1])  # Native, trusted events.
        assert 'x' not in outcomes[1][0].lower()  # Keydown cancellation is respected.
    finally:
        tab.close()


@pytest.mark.parametrize("action,value,targeted", [
    ("text", "test capture feedback", True),
    ("text", "test action item", True),
    ("keystroke chars", "test capture feedback", True),
    ("keystroke chars", "test action item", False),
])
def test_text_with_deferred_model_updates_keeps_all_characters(page, monkeypatch, action, value, targeted):
    tab = page.context.browser.new_page()
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_: "passed")
    try:
        tab.set_content('''<textarea id="field"></textarea><script>
            window.pending = 0;
            document.querySelector('#field').addEventListener('input', async event => {
                const field = event.target;
                let value = field.value;
                if (value.length > 1) {
                    value = await Promise.resolve(value);
                    window.pending++;
                    setTimeout(() => { field.value = value; window.pending--; }, 10);
                }
            });
        </script>''')
        for _ in range(3):
            tab.locator('#field').fill('')
            rows = [("id", "element parameter", "field")] if targeted else []
            rows.append((action, "action", value))
            run = (playwright_actions.Enter_Text_In_Text_Box if action == "text"
                   else playwright_actions.Keystroke_For_Element)
            assert run(rows) == "passed"
            tab.wait_for_function('pending === 0')
            assert tab.locator('#field').input_value() == value
    finally:
        tab.close()


def test_delayed_text_releases_each_key_before_waiting(page, monkeypatch):
    tab = page.context.browser.new_page()
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_args: "passed")
    try:
        tab.set_content('''<textarea id="field"></textarea><script>
            window.heldKeys = [];
            const field = document.querySelector('#field');
            let held = false;
            field.addEventListener('keydown', event => {
                if (event.key.length !== 1 || event.ctrlKey || event.metaKey) return;
                held = true;
                setTimeout(() => heldKeys.push(held), 25);
            });
            field.addEventListener('keyup', () => { held = false; });
        </script>''')
        assert playwright_actions.Enter_Text_In_Text_Box([
            ("id", "element parameter", "field"),
            ("delay", "optional parameter", "0.1"),
            ("text", "action", "ab"),
        ]) == "passed"
        tab.wait_for_function("heldKeys.length === 2")
        assert tab.locator('#field').input_value() == "ab"
        assert tab.evaluate("heldKeys") == [False, False]
    finally:
        tab.close()


@pytest.mark.parametrize("destination", ["default", "directory", "file", "collision", "duplicate"])
def test_download_uses_run_folder_and_preserves_existing_files(page, monkeypatch, tmp_path, destination):
    tab = page.context.browser.new_page()
    initial = tmp_path / "initial_download_folder"
    initial.mkdir()
    target = tmp_path / "downloads"
    target.mkdir()
    original = initial / "template.json"
    if destination == "duplicate":
        original.write_text("original download")
    if destination == "collision":
        (target / "template.json").write_text("existing destination")
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions, "get_page", lambda: tab)
    monkeypatch.setattr(playwright_actions.ConfigModule, "get_config_value", lambda *_args: str(initial))
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_args, **_kwargs: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", lambda *_args: "passed")
    try:
        tab.set_content('''<a id="download" download="template.json"
            href='data:application/json,{"codes":[]}'>Download</a>''')
        rows = [("id", "element parameter", "download"), ("click and download", "action", "")]
        if destination in ("directory", "collision"):
            rows.append(("folder path", "optional parameter", str(target)))
        elif destination == "file":
            rows.append(("filepath", "optional parameter", str(target / "renamed.json")))
        result = playwright_actions.Click_and_Download(rows)
        if destination == "collision":
            assert result == "zeuz_failed"
            assert (target / "template.json").read_text() == "existing destination"
            assert json.loads(original.read_text()) == {"codes": []}
        else:
            assert result == "passed"
            if destination == "duplicate":
                assert original.read_text() == "original download"
                downloaded = initial / "template (1).json"
            elif destination == "default":
                downloaded = original
            else:
                downloaded = target / ("renamed.json" if destination == "file" else "template.json")
                assert not original.exists()
            assert json.loads(downloaded.read_text()) == {"codes": []}
    finally:
        tab.close()


def test_failed_download_removes_only_its_reserved_file(tmp_path):
    existing = tmp_path / "template.json"
    existing.write_text("existing download")

    def fail_save(path):
        Path(path).write_text("partial download")
        raise RuntimeError("download interrupted")

    download = SimpleNamespace(suggested_filename="template.json", save_as=fail_save)
    with pytest.raises(RuntimeError, match="download interrupted"):
        playwright_actions._save_download(download, tmp_path)
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_text() == "existing download"


def test_batched_text_drains_queued_keys_before_reporting_error(page, monkeypatch):
    finished = []

    async def down(key):
        await asyncio.sleep(0)
        if key == 'a':
            raise ValueError('key dispatch failed')

    async def up(key):
        for _ in range(3):
            await asyncio.sleep(0)
        finished.append(key)

    monkeypatch.setattr(page.keyboard._impl_obj, "down", down)
    monkeypatch.setattr(page.keyboard._impl_obj, "up", up)
    element = SimpleNamespace(type=lambda _: None,
                              owner_frame=lambda: page.main_frame)
    with pytest.raises(ValueError, match='key dispatch failed'):
        playwright_actions._type_text(element, 'ab')
    assert finished == ['a', 'b']


@pytest.mark.parametrize("option", ["allow hidden", "allow_hidden", "allow disable", "allow_disable"])
def test_target_options_in_both_list_actions(page, monkeypatch, option):
    tab = page.context.browser.new_page()
    saved = {}
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: tab)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables",
                        lambda name, value: saved.__setitem__(name, value) or "passed")
    try:
        tab.set_content('<section id="root"><button id="shown">Shown</button>'
                        '<button id="hidden" hidden>Hidden</button></section>')
        for value, expected in [("yes", ["shown", "hidden"]), ("no", ["shown"])]:
            rows = [("id", "element parameter", "root"),
                    ("attributes", "target parameter", f'tag="button", {option}="{value}", return="id"')]
            assert playwright_actions.save_attribute_values_in_list(rows + [
                ("save attribute values in list", "action", "values"),
            ]) == "passed"
            assert saved["values"] == expected
            assert playwright_actions.save_web_elements_in_list(rows + [
                ("save web elements in list", "action", "elements"),
            ]) == "passed"
            assert [element.get_attribute('id') for element in saved["elements"]] == expected
    finally:
        tab.close()


def test_evaluator_text_does_not_reselect_existing_user(page, monkeypatch):
    saved = {}

    def save(name, value, **_kwargs):
        saved[name] = value
        return "passed"

    monkeypatch.setattr(playwright_actions.sr, "Set_Shared_Variables", save)
    monkeypatch.setattr(playwright_actions.sr, "Get_Shared_Variables", lambda *_: 0)
    test_page = page.context.browser.new_page()
    monkeypatch.setattr(playwright_actions, "get_driver", lambda: test_page)
    try:
        test_page.set_content(
            '<div id="evaluators"><button class="user-tags" style="white-space:pre">Existing Test User </button></div>'
        )
        assert test_page.locator("button").inner_text().endswith(" ")
        assert playwright_actions.save_attribute_values_in_list([
            ("id", "element parameter", "evaluators"),
            ("attributes", "target parameter", 'tag="button", return="text"'),
            ("save attribute values in list", "action", "existing"),
        ]) == "passed"
        # Match Selenium's observed whitespace handling using synthetic names.
        assert saved["existing"] == ["Existing Test User"]
        wanted = ["New Test User", "Existing Test User"]
        assert [name for name in wanted if name not in saved["existing"]] == ["New Test User"]
        assert playwright_actions.Save_Attribute([
            ("tag", "element parameter", "button"),
            ("text", "save parameter", "name"),
        ]) == "passed"
        assert saved["name"] == "Existing Test User"
        for mode in ("validate full text", "validate partial text"):
            assert playwright_actions.Validate_Text([
                ("tag", "element parameter", "button"),
                (mode, "action", "Existing Test User"),
            ]) == "passed"
    finally:
        test_page.close()


def test_missing_validation_element_logs_locator_failure(monkeypatch):
    logs = []
    root = SimpleNamespace(locator=lambda _selector: SimpleNamespace(count=lambda: 0))
    monkeypatch.setattr(LocateElement.CommonUtil, "ExecLog", lambda *args: logs.append(args))
    monkeypatch.setattr(
        playwright_actions, "_element",
        lambda rows: LocateElement._playwright_get_element(rows, root, element_wait=0),
    )
    assert playwright_actions.Validate_Text([
        ("tag", "element parameter", "button"),
        ("*text", "element parameter", "Existing Test User"),
        ("validate partial text", "action", "Existing Test User"),
    ]) == "zeuz_failed"
    assert any("Unable to locate" in message and "matches=0" in message and level == 3
               for _module, message, level in logs)


def test_hidden_disabled_frame_and_shadow(page):
    disabled = LocateElement.Get_Element(
        [("id", "element parameter", "disabled")],
        page,
        element_wait=0.5,
    )
    assert disabled.inner_text() == "Disabled"

    hidden = LocateElement.Get_Element(
        [
            ("id", "element parameter", "hidden"),
            ("allow hidden", "optional parameter", "true"),
        ],
        page,
        element_wait=0.5,
    )
    assert hidden.inner_text() == "Hidden"

    zero_height = LocateElement.Get_Element(
        [("id", "element parameter", "zero-height")], page, element_wait=0.5
    )
    assert zero_height.inner_text() == "Visible child"

    frame = next(frame for frame in page.frames if frame != page.main_frame)
    assert (
        LocateElement.Get_Element(
            [("id", "element parameter", "inside")], frame, element_wait=0.5
        ).inner_text()
        == "Inside"
    )

    shadow = LocateElement.Get_Element(
        [
            ("tag", "sr 1 element parameter", "x-host"),
            ("css selector", "element parameter", ".shadow-target"),
        ],
        page,
        element_wait=0.5,
    )
    assert shadow.inner_text() == "shadow"
