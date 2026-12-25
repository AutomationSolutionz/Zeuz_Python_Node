"""Resolve browser actions on the worker that owns the Playwright sessions."""

import sys

from Framework.Built_In_Automation.Shared_Resources import BuiltInFunctionSharedResources as sr
from Framework.Utilities import CommonUtil, browser_processes


def _backends():
    # Avoid importing Selenium before the run has installed its dependency settings.
    selenium = sys.modules.get(f"{__package__}.Selenium.BuiltInFunctions")
    playwright = sys.modules.get(f"{__package__}.Playwright.BuiltInFunctions")
    return selenium, playwright


def _sessions(selenium, playwright):
    return {
        "selenium": selenium._session().selenium_details if selenium else {},
        "playwright": playwright._browser_state.playwright_details if playwright else {},
    }


def restore_active():
    """Rebuild the public view from live sessions, including after a test-case reset."""
    selenium, playwright = _backends()
    sessions = _sessions(selenium, playwright)
    native, pages = sessions["selenium"], sessions["playwright"]
    owners = {key: backend for backend, entries in sessions.items() for key in entries}
    if selenium:
        owners.update(dict.fromkeys(selenium.pending_quits(), "selenium"))
    # A failed close is still addressable for retry, but its page may already be gone.
    pages = {key: state for key, state in pages.items() if not state.get("retry_close")}
    sr.Set_Shared_Variables("zeuz_browser_backends", owners)
    active = sr.Get_Shared_Variables("zeuz_active_browser_backend", log=False)
    if not pages:
        sr.Remove_From_Shared_Variables("playwright_page")
    if native and (active == "selenium" or not pages):
        key = selenium._session().current_driver_id
        if key not in native:
            key = next(iter(native))
        selenium._session().current_driver_id = key
        selenium._session().selenium_driver = native[key]["driver"]
        selenium._publish_active_browser()
    elif pages:
        key = playwright._browser_state.current_driver_id
        playwright._set_active(key if key in pages else next(iter(pages)))
    else:
        if selenium:
            selenium._session().selenium_driver = None
        for key in ("selenium_driver", "common_driver", "zeuz_active_browser_backend"):
            sr.Remove_From_Shared_Variables(key)
        if browser_processes.parallel():
            CommonUtil._journey_screen.capture = ("none", None)
        elif CommonUtil.screen_capture_type == "web":
            CommonUtil.screen_capture_driver = None


def target(rows):
    driver_id = backend = ""
    for left, middle, right in rows:
        key = left.strip().lower().replace(" ", "").replace("_", "").replace("-", "")
        if key in ("driverid", "drivertag"):
            driver_id = right.strip() or "default"
        elif key == "browserdriver" and "optional" in middle.lower():
            backend = right.strip().lower()
    return driver_id, backend


def _dispatch(rows, switch):
    driver_id, backend = target(rows)
    if switch and not driver_id:
        driver_id = "default"
    selenium, playwright = _backends()
    modules = {"selenium": selenium, "playwright": playwright}
    sessions = _sessions(selenium, playwright)
    if not switch and selenium:
        sessions["selenium"] = {**sessions["selenium"], **selenium.pending_quits()}
    if switch:
        sessions["playwright"] = {key: state for key, state in sessions["playwright"].items()
                                  if not state.get("retry_close")}
    targets = [key for key in modules if not backend or key == backend]
    if driver_id:
        targets = [key for key in targets if driver_id in sessions[key]]
    if not targets or (driver_id and len(targets) != 1):
        reason = "not found" if not targets else "ambiguous, specify browser driver"
        CommonUtil.ExecLog(__name__, f"Browser ID '{driver_id}' {reason}", 3)
        return "zeuz_failed"
    if switch:
        return modules[targets[0]].Switch_Browser(rows)

    failed = False
    for key in targets:
        module = modules[key]
        if module is None:
            continue
        try:
            if module._close_sessions(driver_id) != "passed":
                failed = True
        except Exception as error:
            CommonUtil.ExecLog(__name__, f"Cannot close {key}: {error}", 3)
            failed = True
    try:
        restore_active()
    except Exception as error:
        CommonUtil.ExecLog(__name__, f"Cannot restore active browser: {error}", 3)
        failed = True
    return "zeuz_failed" if failed else "passed"


def switch_browser(rows):
    return _dispatch(rows, True)


def teardown(rows):
    return _dispatch(rows, False)


teardown._zeuz_thread_affine = True
switch_browser._zeuz_thread_affine = True
