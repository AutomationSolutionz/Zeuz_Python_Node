"""
    Sequential Actions - Main Functions
    Function: Handles incoming step data and distributes it to the specified functions
    
    Instructions for adding new functionality
        Adding new actions:
            Add to the actions dictionary - module and name must be lowercase with single spaces, function should be the exact spelling of the function name
            
        Adding new Sub-Field keywords
            Add to the action_support list - must be lowercase with single spaces
            
        Adding a new dynamically called module
            Add to the load_sa_modules() function, follow same format as other sections
"""

# Dictionary of supported actions and their respective modules
# Rules: Action NAME must be lower case, no underscores, single
# spaces, no trailing whitespace. Module names must match those used
# in load_sa_modules()
# Common module: These are functions that are common to multiple Built
# In Functions, which have special handling. See common_functions.py
# where they are stored for more information.
# Caveat: Modules that are common to more than one built in function
# are listed here as with the module set to "common". If there is a
# "common" function, and another module with the same name created
# here, there may be a conflict, and the wrong function may execute

from .action_declarations.info import actions, sub_field_match, supported_platforms

# Import modules
import inspect
import os
import sys
import time
import json
import subprocess
import threading
import queue
from concurrent.futures import ThreadPoolExecutor
import concurrent.futures
from datetime import datetime
import pytz
import re
import copy
import traceback

from . import common_functions as common, performance_action  # Functions that are common to all modules
from Framework.Built_In_Automation.Shared_Resources import BuiltInFunctionSharedResources as sr
from Framework.Utilities import ConfigModule
from Framework.Utilities.verbose_log import vtimed, vtimed_func, vlog
from Framework.Built_In_Automation.Shared_Resources import LocateElement
from Framework.Utilities import CommonUtil, node_health, node_watchdog, x11_utils, browser_processes
from Framework.Utilities.CommonUtil import (
    passed_tag_list,
    failed_tag_list,
)  # Allowed return strings, used to normalize pass/fail
from .performance_action import performance_action_handler
from .time_base_performance_action import time_base_performance_action_handler
from .lorust_performance_action import lorust_performance_action_handler

from rich.style import Style
from rich.table import Table
from rich.console import Console
from rich.box import SQUARE
from rich.padding import Padding

rich_print = Console().print

MODULE_NAME = inspect.getmodulename(__file__)
temp_ini_file = os.path.join(
        os.path.join(
            os.path.abspath(__file__).split("Framework")[0],
            os.path.join(
                "AutomationLog",
                ConfigModule.get_config_value("Advanced Options", "_file"),
            ),
        )
    )
# Initialize bypass data set (need to be global, so separate test cases can access them)
bypass_data_set = []
bypass_row = []
loaded_modules = []
load_testing = False
loop_result_for_load_testing = True
thread_pool = None
step_exit_fail_called = False
step_exit_pass_called = False


# --- Per-action timeout enforcement (action_timeout shared variable) ----------
# Every action ends up at Action_Handler -> run_function(data_set). To guarantee
# that no single action can hang the whole test run, we run the action on a
# dedicated worker thread and wait at most `action_timeout` seconds for it.
#
# A single, *reused* worker thread is used (not one-per-action) so libraries
# with thread affinity -- notably browser-driver APIs --
# keep running on the same thread across actions. Python cannot force-kill a
# thread that is stuck inside a blocking call, so on timeout we stop waiting,
# abandon the worker (it is a daemon thread, so it never blocks node shutdown),
# spin up a fresh worker for the next action, and report the step as failed.
# The abandoned worker exits once its action returns. If it never does, the
# node restarts itself after the run (see node_health and node_cli.py).
_DEFAULT_ACTION_TIMEOUT = 1800
_action_worker = None
_action_worker_local = threading.local()


class _ActionDeadlineExceeded(TimeoutError):
    """Only raised by the worker when its caller's deadline expires."""

    def __init__(self, action):
        super().__init__("Worker deadline exceeded")
        self.target = action.target


class _ActionTimeoutWorker:
    """A single long-lived daemon thread that runs one action at a time."""

    def __init__(self, journey=None):
        self._in_q = queue.Queue()
        self._state_lock = threading.Condition()
        self._running_job = None
        self.owns_playwright = False
        self.journey = journey
        self._cancelled = False
        self.thread = threading.Thread(
            target=self._loop, name="zeuz_action_worker", daemon=True
        )
        self.thread.start()

    def _loop(self):
        _action_worker_local.in_worker = True
        while True:
            item = self._in_q.get()
            if item is None:
                return
            job, func, args, result = item
            with self._state_lock:
                self._running_job = job
                if self._cancelled:
                    job.cancelled.set()
            try:
                with browser_processes.action_scope(job, self.journey):
                    result.set_result(func(*args))
            except BaseException as error:
                result.set_exception(error)
            finally:
                pw = sys.modules.get("Framework.Built_In_Automation.Web.Playwright.BuiltInFunctions")
                state = getattr(pw, "_browser_state", None)
                self.owns_playwright = state is not None and state._playwright is not None
                del item, func, args, result
                with self._state_lock:
                    self._running_job = None
                    self._state_lock.notify_all()

    def cancel(self):
        with self._state_lock:
            self._cancelled = True
            if self._running_job is not None:
                self._running_job.cancelled.set()

    def is_stuck(self, grace=0):
        with self._state_lock:
            return self._cancelled or not self._state_lock.wait_for(
                lambda: self._running_job is None or not self._running_job.cancelled.is_set(),
                timeout=grace,
            )

    def retire(self):
        self._in_q.put(None)

    def run(self, func, args, timeout):
        # Each call receives its own result, even when a late action and
        # cleanup have different waiting threads. Only wait() sets a deadline.
        result = concurrent.futures.Future()
        job = browser_processes.Action()
        self._in_q.put((job, func, args, result))
        done, _ = concurrent.futures.wait([result], timeout=timeout)
        if not done:
            job.cancelled.set()
            raise _ActionDeadlineExceeded(job)
        return result.result()


def _force_kill_hung_browser_sessions(target):
    """Interrupt only the browser actually accessed by the expired action."""
    try:
        browser_processes.interrupt_browser(target)
    except Exception as error:
        CommonUtil.ExecLog(MODULE_NAME, f"Browser recovery failed: {error}", 3)


def close_playwright_sessions(timeout=15):
    """Submit even behind a late action. Only its owner can close sync objects."""
    pw = sys.modules.get("Framework.Built_In_Automation.Web.Playwright.BuiltInFunctions")
    if pw is None:
        return True
    worker = _action_worker
    if worker is None or threading.current_thread() is worker.thread:
        return pw.Tear_Down_Selenium() == "passed"
    try:
        return worker.run(pw.Tear_Down_Selenium, (), timeout) == "passed"
    except _ActionDeadlineExceeded:
        node_health.track_timed_out_worker(worker)
        CommonUtil.ExecLog(MODULE_NAME, "Timed out waiting for Playwright shutdown", 3)
        return False


_JOURNEY_CLOSE_TIMEOUT = 15


def _close_journey():
    # Run on the journey's own thread to preserve Playwright sync affinity.
    pw = sys.modules.get("Framework.Built_In_Automation.Web.Playwright.BuiltInFunctions")
    se = sys.modules.get("Framework.Built_In_Automation.Web.Selenium.BuiltInFunctions")
    success = True
    try:
        if pw is not None:
            success = pw._teardown(publish=False) == "passed"
    finally:
        if se is not None and se._session().selenium_details:
            success = se.Tear_Down_Selenium() == "passed" and success
    return success


class _PerformanceBatch:
    """Prevent queued journeys from starting after their handler has exited."""

    def __init__(self):
        self.failed_cleanup = threading.Event()
        self._lock = threading.Lock()
        self._active = set()
        self._ended = False

    def __call__(self, indices):
        with self._lock:
            if self._ended:
                return "zeuz_failed", []
            worker = _ActionTimeoutWorker(journey=set())
            self._active.add(worker)
        try:
            return _run_performance_journey(indices, worker, self.failed_cleanup)
        finally:
            with self._lock:
                self._active.discard(worker)

    def end(self):
        with self._lock:
            self._ended = True
            for worker in self._active:
                # A time-based handler can time out while journeys are in flight.
                worker.cancel()
                node_health.track_timed_out_worker(worker)
                self.failed_cleanup.set()
            if self.failed_cleanup.is_set():
                browser_processes.journey_cleanup_failed.set()


def _run_performance_journey(action_indices, worker=None, failed_cleanup=None):
    # Keep a hung sync close from trapping the performance pool indefinitely.
    # Each journey owns a dedicated thread, including its browser teardown.
    worker = worker or _ActionTimeoutWorker(journey=set())
    try:
        result = worker.run(Run_Sequential_Actions, (action_indices,), None)
    finally:
        # Capture late renderers before a closing transport can orphan them.
        try:
            browser_processes.snapshot(worker.journey)
            verified = True
        except Exception as error:
            verified = False
            CommonUtil.ExecLog(MODULE_NAME, f"Performance browser snapshot failed: {error}", 3)
        try:
            closed = worker.run(_close_journey, (), _JOURNEY_CLOSE_TIMEOUT)
        except Exception as error:
            closed = False
            node_health.track_timed_out_worker(worker)
            CommonUtil.ExecLog(MODULE_NAME, f"Performance browser cleanup failed: {error}", 3)
        finally:
            worker.retire()
        try:
            closed = browser_processes.stop_journey(worker.journey) and closed and verified
        except Exception as error:
            CommonUtil.ExecLog(MODULE_NAME, f"Performance browser verification failed: {error}", 3)
            closed = False
        if not closed and failed_cleanup is not None:
            failed_cleanup.set()
    if not closed:
        return "zeuz_failed", []
    return result


def _get_action_timeout():
    """Resolve the `action_timeout` shared variable to seconds (float).

    Defaults to 300. A value <= 0 disables the cap. Anything unparsable falls
    back to the default.
    """
    try:
        val = sr.Get_Shared_Variables("action_timeout", log=False)
        if val in failed_tag_list or val is None or val == "":
            return _DEFAULT_ACTION_TIMEOUT
        return float(str(val).strip())
    except Exception:
        return _DEFAULT_ACTION_TIMEOUT


def _run_action_with_timeout(run_function, data_set):
    """Execute run_function(data_set), enforcing the action_timeout cap.

    Returns the action's result, or "zeuz_failed" (with a logged error) if it
    exceeds action_timeout. Runs the action inline -- with no timeout wrapper --
    when the cap is disabled, during load/performance testing (those manage
    their own timeout and run many actions in parallel threads), or for nested
    action calls already executing on the worker thread.
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    global _action_worker

    # A desktop action on a dead X connection would hang until the timeout.
    for message, level in x11_utils.ensure_pyautogui_display():
        CommonUtil.ExecLog(sModuleInfo, message, level)

    timeout = _get_action_timeout()

    thread_affine = getattr(run_function, "_zeuz_thread_affine", False)
    if getattr(_action_worker_local, "in_worker", False):
        return run_function(data_set)
    if (
        load_testing or getattr(CommonUtil, "load_testing", False)
        or (not thread_affine and timeout <= 0)
    ):
        # No time limit applies here, so the node watchdog must not apply one either.
        with node_watchdog.allow_quiet_for_action(None):
            return run_function(data_set)

    if _action_worker is None:
        _action_worker = _ActionTimeoutWorker()

    if _action_worker.is_stuck(grace=0.01):
        # Only a worker that owns a browser session is kept after a timeout
        # (see below). While its timed-out action is still running, this action
        # could only wait behind it for the whole action_timeout and then fail
        # the same way, for every remaining action of the test case.
        CommonUtil.ExecLog(
            sModuleInfo,
            "An earlier action exceeded the action_timeout and is still running, so this action "
            "cannot start. Marking the step as failed.",
            3,
        )
        return "zeuz_failed"

    try:
        with node_watchdog.allow_quiet_for_action(timeout):
            return _action_worker.run(run_function, (data_set,), timeout if timeout > 0 else None)
    except _ActionDeadlineExceeded as expired:
        timed_out_worker = _action_worker
        # Keep thread-affine sessions on their owning worker if the call finishes late.
        if not thread_affine and not timed_out_worker.owns_playwright:
            _action_worker = None
            timed_out_worker.retire()
        node_health.track_timed_out_worker(timed_out_worker)
        if expired.target is not None:
            _force_kill_hung_browser_sessions(expired.target)
        CommonUtil.ExecLog(
            sModuleInfo,
            "Action exceeded the action_timeout of %s second(s) and was aborted. "
            "Marking the step as failed." % timeout,
            3,
        )
        for message, level in x11_utils.recover_x11_for_hung_thread(timed_out_worker.thread):
            CommonUtil.ExecLog(sModuleInfo, message, level)
        return "zeuz_failed"
    except TimeoutError as error:
        CommonUtil.ExecLog(sModuleInfo, f"Action raised TimeoutError: {error}", 3)
        return "zeuz_failed"


def _get_conditional_element(args):
    data_set, module, wait = args
    return LocateElement.Get_Element(
        data_set, globals()[module].get_driver(), element_wait=wait
    )


_get_conditional_element._zeuz_thread_affine = True

from pathlib import Path
if os.path.exists(Path(__file__).parent.parent.parent.parent / "bypass.json"):
    bypass_exist = True
else:
    bypass_exist = False


def load_sa_modules(
    module,
):  # Load module "AS" must match module name we get from step data (See actions variable above)
    """ Dynamically loads modules when needed """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function Start", 0)

    try:
        global loaded_modules
        loaded_modules.append(
            module
        )  # Save the module name - we need to check it under certain circumstances

        if module == "common":
            pass  # Already imported at top of this file
        elif module == "database":
            global database
            from Framework.Built_In_Automation.Database import (
                BuiltInFunctions as database
            )
        elif module == "appium":
            global appium
            from Framework.Built_In_Automation.Mobile.CrossPlatform.Appium import (
                BuiltInFunctions as appium,
            )
        elif module == "selenium":
            global selenium
            from Framework.Built_In_Automation.Web.Selenium import (
                BuiltInFunctions as selenium,
            )
        elif module == "playwright":
            global playwright
            from Framework.Built_In_Automation.Web.Playwright import (
                BuiltInFunctions as playwright,
            )
        elif module == "rest":
            global rest
            from Framework.Built_In_Automation.Web.REST import BuiltInFunctions as rest
        elif module == "utility":
            global utility
            from Framework.Built_In_Automation.Built_In_Utility.CrossPlatform import (
                BuiltInUtilityFunction as utility,
            )
        elif module == "xml":
            global xml
            from Framework.Built_In_Automation.XML import BuiltInFunctions_XML as xml
        elif module == "desktop":
            global desktop
            from Framework.Built_In_Automation.Desktop.CrossPlatform import (
                BuiltInFunctions as desktop,
            )
        elif module == "windows":
            global windows
            from Framework.Built_In_Automation.Desktop.Windows import (
                BuiltInFunctions as windows,
            )
        elif module == "linux":
            global linux
            from Framework.Built_In_Automation.Desktop.Linux import (
                BuiltInFunctions as linux,
            )
        elif module == "performance":
            global performance
            from Framework.Built_In_Automation.Performance_Testing import (
                BuiltInFunctions as performance,
            )
        elif module == "security":
            global security
            from Framework.Built_In_Automation.Security import (
                BuiltInFunctions as security
            )
        else:
            CommonUtil.ExecLog(
                sModuleInfo, "Invalid sequential actions module: %s" % module, 3
            )
            return "zeuz_failed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())
    return "passed"


def _console_enabled():
    value = sr.Get_Shared_Variables("zeuz_collect_browser_log", log=False)
    return str(value).strip().lower() not in ("false", "no", "off", "disable")


def _write_console(rows):
    for row in rows:
        CommonUtil.ExecLog(
            "write_browser_logs : " + MODULE_NAME, row["message"], 6,
            print_Execlog=CommonUtil.show_browser_log,
        )


@vtimed_func("SA.write_browser_logs")
def write_browser_logs(_data_set=(), *, step_end=True):
    if browser_processes.action_cancelled():
        return
    try:
        pw = sys.modules.get("Framework.Built_In_Automation.Web.Playwright.BuiltInFunctions")
        enabled = _console_enabled()
        if pw is not None:
            pw.flush_bridge_logs(_write_console if enabled else None, force=step_end)
        driver = sr.Get_Shared_Variables("selenium_driver", log=False)
        native = sys.modules.get("Framework.Built_In_Automation.Web.Selenium.BuiltInFunctions")
        if native is not None and native.flush_driver_logs(
            driver, _write_console if enabled else None, force=step_end
        ):
            return
        if not step_end or not enabled:
            return
        # Reading the bridge again would consume the raw reader's saved records.
        if pw is not None and any(
            state.get("selenium_bridge") is driver for state in pw._browser_state.playwright_details.values()
        ):
            return
        if callable(getattr(driver, "get_log", None)):
            _write_console(driver.get_log("browser"))
    except Exception as error:
        CommonUtil.ExecLog(MODULE_NAME, f"Unable to collect browser logs: {type(error).__name__}", 2)


write_browser_logs._zeuz_thread_affine = True


def _flush_step_logs():
    # Never replace a failed action's exception with an error scheduling logging.
    try:
        driver = sr.Get_Shared_Variables("selenium_driver", log=False)
        native = sys.modules.get("Framework.Built_In_Automation.Web.Selenium.BuiltInFunctions")
        if ((_action_worker is not None and _action_worker.owns_playwright)
                or (native is not None and native._session().selenium_details)
                or callable(getattr(driver, "get_log", None))):
            _run_action_with_timeout(write_browser_logs, [])
    except Exception as error:
        CommonUtil.ExecLog(MODULE_NAME, f"Unable to flush browser logs: {type(error).__name__}", 2)


deprecateLog = True
def get_data_set_nums(action_value, step_loop=False):
    try:
        action_value = action_value.replace(" ", "").replace("_", "").lower()
        data_set_nums = []
        global deprecateLog

        if step_loop and 'nextactions' in action_value:
            CommonUtil.ExecLog("get_data_set_nums", "'next_actions' is not valid in step loop", 3)
            return []
        if not step_loop and 'nextsteps' in action_value:
            CommonUtil.ExecLog("get_data_set_nums", "'next_steps' is only valid in step looping", 3)
            return []

        action_value = action_value.replace('nextactions', str([i for i in range(int(CommonUtil.current_action_no)+1, len(CommonUtil.all_step_dataset[int(CommonUtil.current_step_no)-1])+1)])[1:-1])
        action_value = action_value.replace('nextsteps', str([i for i in range(int(CommonUtil.current_step_no)+1, len(CommonUtil.all_step_dataset))])[1:-1])
        if 'next' in action_value:
            for each in set(['next' + m for m in re.findall(r'next([-+]\d+)?', action_value)]):
                if each == 'next':
                    continue
                if step_loop:
                    action_value = action_value.replace(each, str(eval(each.replace('next', str(int(CommonUtil.current_step_no)+1)))))
                else:
                    action_value = action_value.replace(each, str(eval(each.replace('next', str(int(CommonUtil.current_action_no)+1)))))
            if step_loop:
                action_value = action_value.replace('next', str(int(CommonUtil.current_step_no) + 1))
            else:
                action_value = action_value.replace('next', str(int(CommonUtil.current_action_no)+1))
        if 'this' in action_value:
            for each in set(['this' + m for m in re.findall(r'this([-+]\d+)?', action_value)]):
                if each == 'this':
                    continue
                if step_loop:
                    action_value = action_value.replace(each, str(eval(each.replace('this', str(int(CommonUtil.current_step_no))))))
                else:
                    action_value = action_value.replace(each, str(eval(each.replace('this', str(int(CommonUtil.current_action_no))))))
            if step_loop:
                action_value = action_value.replace('this', str(int(CommonUtil.current_step_no)))
            else:
                action_value = action_value.replace('this', str(int(CommonUtil.current_action_no)))

        action_value = action_value.replace('to', '-')
        if "if" in action_value:
            valid, data = ('0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '-', ','), ""
            for i in action_value:
                if i in valid:
                    data += i
            data_set_nums += get_data_set_nums(data)

        else:
            splitted = str(action_value).split(",")
            for each in splitted:
                try:
                    if "-" in each:
                        start, end = each.replace(" ","").split("-")
                        for i in range(int(start), int(end)+1):
                            data_set_nums.append(i-1)
                    elif each.strip().lower() in ("pass", "passed", "passes"):
                        data_set_nums.append("p")
                        break
                    elif each.strip().lower() in ("fail", "failed", "fails"):
                        data_set_nums.append("f")
                        break
                    else:
                        string = each.strip()
                        data_set_nums.append(int(string)-1)
                except:
                    pass

        return data_set_nums
    except:
        return []


def if_else_log_for_actions(left, next_level_step_data, statement="if"):
    log_actions = []
    for i in next_level_step_data:
        if "p" == i:
            log_actions.append("Step pass")
            break
        elif "f" == i:
            log_actions.append("Step fail")
            break
        log_actions.append(i+1)
    log_actions = str(log_actions).replace("'", "")

    if statement == "else":
        return "Entered 'else' statement\nRunning actions: " + log_actions
    elif statement == "element":
        return left + "Running actions: " + log_actions
    return left + ".... condition matched\n" + "Running actions: " + log_actions


@vtimed_func("SA.If_else_action")
def If_else_action(step_data, data_set_no, executed_results=None):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        data_set = step_data[data_set_no]
        next_level_step_data = []
        inner_skip, outer_skip = [], []
        condition_matched = False
        if_exists = False
        data_set_for_log, row_index = data_set, 0
        data_set = common.shared_variable_to_value(data_set)
        global deprecateLog, step_exit_fail_called, step_exit_pass_called
        step_exit_fail_called = False
        step_exit_pass_called = False
        deprecateLog = True
        if data_set in failed_tag_list:
            return "zeuz_failed", []

        for left, _, right in data_set:
            statement = ""
            operator = ""
            operators = {" |==| ": 0, " |!=| ": 0, " |<=| ": 0, " |>=| ": 0, " |>| ": 0, " |<| ": 0, " |in| ": 0}
            statements = ("elif", "else if", "else", "if")
            for i in statements:
                if left.lower().find(i) == 0:
                    statement = i
                    break
            if statement == 'else if':
                left = 'elif' + left[len(statement):]
                statement = 'elif'
                if CommonUtil.debug_status:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Syntax error. Convert 'else if' to 'elif'",
                        3,
                    )
            if statement not in statements:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Specify a statement among (if, elif, else) and add a <single space> after that",
                    3,
                )
                return "zeuz_failed", []

            if statement != "else":
                for i in operators:
                    if i in left:
                        operators[i] += 1

                if sum(operators.values()) == 0:
                    for i in operators:
                        if i.strip() in left:
                            operators[i] += 1

                if sum(operators.values()) == 1:
                    for i in operators:
                        if operators[i] == 1:
                            operator = i.strip()
                            break
                else:
                    # need regex to handle more than one operators to separate operator and right/left values
                    pass

            try:
                """Actual format: Statement <single space> Lvalue <single space> operator <single space> Rvalue
                Lvalue and Rvalue can have spaces at starting or ending so don't try stripping them. it can manipulate
                their actual values. Suppose, %|XY|% = "Hello " stripping will remove the last space"""

                if statement != "else" and operator:
                    Lvalue, Rvalue = left[len(statement + " "):].split(operator)  # remove "if "
                    Lvalue = Lvalue[:-1] if Lvalue[-1] == " " else Lvalue  # remove 1 space before the operator
                    Rvalue = Rvalue[1:] if Rvalue[0] == " " else Rvalue  # remove 1 space after the operator
                    Lvalue, Rvalue = CommonUtil.parse_value_into_object(Lvalue), CommonUtil.parse_value_into_object(Rvalue)
            except:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Couldn't parse Left and Right values",
                    3,
                )
                return "zeuz_failed", []

            def check_operators():
                nonlocal outer_skip, next_level_step_data, condition_matched
                if statement == "else":
                    if not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                    return

                try:
                    if eval(left[len(statement):], sr.shared_variables) and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                except SyntaxError as e:
                    if CommonUtil.debug_status:
                        original = data_set_for_log[row_index][0]
                        spaces = sorted([i for i in [original.find('%|'), original.find(operator)] if i != -1][:2])
                        wrong = f"   {original}\n   {' ' * spaces[0]}^^"
                        if len(spaces) == 2:
                            wrong += f"{' ' * (spaces[1] - spaces[0] - 2)}^^"

                        correct = original.replace(operator, operator[1:-1]) if operator else left
                        correct = correct.replace('%|', '').replace('|%', '')
                        correct = statement + correct[len(statement):]

                        true = re.findall(r'==\s*True', correct)
                        if len(true) > 0:
                            for i in true:
                                correct_2 = correct.replace(i, "")
                                try:
                                    if eval(correct[len(statement):], sr.shared_variables) == eval(correct_2[len(statement):], sr.shared_variables):
                                        correct = correct_2
                                except:
                                    pass
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            f"{wrong}\nSyntax error. Correction:\n   {correct}\nPlease migrate all if_else actions to this new dataset that is exactly similar to python syntax. Previous dataset is deprecated",
                            2,
                        )
                if operator == "|==|":
                    if Lvalue == Rvalue and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                elif operator == "|!=|":
                    if Lvalue != Rvalue and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                elif operator == "|<=|":
                    if Lvalue <= Rvalue and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                elif operator == "|>=|":
                    if Lvalue >= Rvalue and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                elif operator == "|<|":
                    if Lvalue < Rvalue and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                elif operator == "|>|":
                    if Lvalue > Rvalue and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)
                elif operator == "|in|":
                    if Lvalue in Rvalue and not condition_matched:
                        condition_matched = True
                        for i in get_data_set_nums(right):
                            next_level_step_data.append(i)
                        outer_skip += next_level_step_data
                    else:
                        outer_skip += get_data_set_nums(right)

            if statement == "if":
                if_exists = True
                condition_matched = False
                check_operators()
                if condition_matched:
                    log = if_else_log_for_actions(data_set_for_log[row_index][0], next_level_step_data)
                    CommonUtil.ExecLog(sModuleInfo, log, 1)
            elif statement == "elif":
                if not if_exists:
                    CommonUtil.ExecLog(sModuleInfo, "No 'if' statement found. Please define a 'if' statement first", 3)
                    return "zeuz_failed", []
                else_if_log = True if not condition_matched else False
                check_operators()
                if condition_matched and else_if_log:
                    log = if_else_log_for_actions(data_set_for_log[row_index][0], next_level_step_data)
                    CommonUtil.ExecLog(sModuleInfo, log, 1)
            elif statement == "else":
                if not if_exists:
                    CommonUtil.ExecLog(sModuleInfo, "No 'if' statement found. Please define a 'if' statement first", 3)
                    return "zeuz_failed", []
                else_log = True if not condition_matched else False
                check_operators()
                if condition_matched and else_log:
                    log = if_else_log_for_actions(left, next_level_step_data, "else")
                    CommonUtil.ExecLog(sModuleInfo, log, 1)

            row_index += 1

        while "f" in outer_skip: outer_skip.remove("f")
        while "p" in outer_skip: outer_skip.remove("p")
        if next_level_step_data == []:
            CommonUtil.ExecLog(
                sModuleInfo,
                "No conditions matched. Skipping action %s" % [i+1 for i in outer_skip],
                2,
            )

        for data_set_index in next_level_step_data:
            if data_set_index in ("p", "f"):
                outer_skip = [i for i in range(len(step_data))]
                CommonUtil.ExecLog(sModuleInfo, "Step Exit called. Stopping Test Step.", 1)
                if data_set_index == "p":
                    step_exit_fail_called = False   # Actually its already false. just adding for precaution
                    step_exit_pass_called = True
                    return "passed", outer_skip
                else:
                    step_exit_fail_called = True
                    step_exit_pass_called = False
                    return "zeuz_failed", outer_skip
            elif data_set_index >= len(step_data):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "You did not define action %s. So skipping this action index" % str(data_set_index+1),
                    2
                )
                continue
            elif data_set_index == data_set_no:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "You are running an if else action within another if else action. It may create infinite recursion in some cases",
                    3
                )
                return "zeuz_failed"
            if data_set_index not in inner_skip:
                result, skip = Run_Sequential_Actions(
                    [data_set_index], executed_results=executed_results
                ) # Running
                inner_skip = list(set(inner_skip+skip))
                outer_skip = list(set(outer_skip + inner_skip))
                if result in failed_tag_list:
                    return result, outer_skip

        CommonUtil.ExecLog(sModuleInfo, "Conditional action handled successfully", 1)
        return "passed", outer_skip
    except:
        CommonUtil.ExecLog(sModuleInfo, "Error while handling conditional action", 3)
        return CommonUtil.Exception_Handler(sys.exc_info()), []


def sanitize_deprecated_dataset(value):
    '''|==|", "==", "|!=|", "|<=|", "|>=|", "|>|", "|<|", "|in|'''
    r = {
        "%|": "",
        "|%": "",
        "|==|": "==",
        "|!=|": "!=",
        "|<=|": "<=",
        "|>=|": ">=",
        "|>|": ">",
        "|<|": "<",
        "|in|": "in",
    }
    for i in r:
        value = value.replace(i,r[i])
    return value


@vtimed_func("SA.for_loop_action")
def for_loop_action(step_data, data_set_no):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        data_set = step_data[data_set_no]
        outer_skip, inner_skip = [], []
        step_index = int(CommonUtil.current_step_no) - 1
        # Step index while inside a loop and CommonUtil.step_index is the step_index where the step loop is initiated
        global step_exit_fail_called, step_exit_pass_called
        step_exit_fail_called = False
        step_exit_pass_called = False
        deprecation_log = True
        steps = CommonUtil.all_logs_json[CommonUtil.runid_index]["test_cases"][CommonUtil.tc_index]["steps"]
        exit_loop_and_fail = {"pass": [[] for i in range(len(steps))], "fail": [[] for i in range(len(steps))], "cond": []}
        exit_loop_and_cont = {"pass": [[] for i in range(len(steps))], "fail": [[] for i in range(len(steps))], "cond": []}
        continue_next_iter = {"pass": [[] for i in range(len(steps))], "fail": [[] for i in range(len(steps))], "cond": []}
        loop_steps = [[] for i in range(len(steps))]
        data_set = common.shared_variable_to_value(data_set)
        if data_set in failed_tag_list:
            return "zeuz_failed", []

        step_loop = False
        for row in data_set:
            if row[0].strip().lower() == "loop type":
                step_loop = "step" == row[2].strip().lower()

        for row in data_set:
            if deprecation_log and "loop settings" in row[1].lower():
                CommonUtil.ExecLog(sModuleInfo, "This dataset of for loop action is deprecated. Download the latest dataset and use", 2)
                deprecation_log = False
            if row[1].strip().lower() == "for loop action":
                if CommonUtil.debug_status and "next" not in row[2].lower():
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Instead of setting hardcoded action, you can use 'next' keyword in for loop, if else and conditional actions. For example\n" +
                        "next+1,next+4\n" +
                        "next to next+4\n" +
                        f"next {'steps' if step_loop else 'action'}",
                        2
                    )
                values = get_data_set_nums(sr.get_previous_response_variables_in_strings(row[2].strip()), step_loop)
                if step_loop:
                    loop_steps = [list(range(len(CommonUtil.all_step_dataset[i]))) if i in values else [] for i in list(range(len(CommonUtil.all_step_dataset)))]
                    CommonUtil.disabled_step += [i+1 for i in values]
                else:
                    loop_steps[step_index] += values
                # outer_skip += loop_this_data_sets
                left = row[0].strip().lower()
                if not left.strip().startswith("for ") or not left.strip()[4:].strip()[left[4:].strip().find(" ")+1:].strip().startswith("in "):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "You provided a wrong dataset. Please follow the following format:\n" +
                        "(for each_item in %|List|%, for loop action, 2-12)",
                        3
                    )
                    return "zeuz_failed", []
                else:
                    left = row[0].strip()[4:].strip()
                    each_varname, left = left[:left.find(" ")], left[left.find(" "):].strip()[3:].strip()
                    if left.startswith("%|") and left.endswith("|%"):
                        var_name = left.strip("%").strip("|")
                        iterable = sr.parse_variable(var_name)
                        iterable = CommonUtil.ZeuZ_map_code_decoder(iterable)   # Decode if this is a ZeuZ_map_code
                    elif row[1].strip().lower() == "for loop action":
                        iterable = CommonUtil.parse_value_into_object(left)
                        CommonUtil.ExecLog(sModuleInfo, "Looping through a %s: %s" % (type(iterable).__name__, str(iterable)), 1)
            elif row[0].strip().lower().startswith("exit loop and fail"):
                if not row[2].lower().startswith("if"):
                    CommonUtil.ExecLog(sModuleInfo, "'if' keyword is not provided at beginning", 3)
                    return "zeuz_failed", []
                value = row[2].strip()
                if (row[1].strip().lower() == "optional loop control" and "pass" in value.lower()) or (row[1].strip().lower() == "optional loop settings" and re.search(r"if\s+([0-9\-\,\s]+|any)\s+pass", value.lower())):
                    if step_loop:
                        CommonUtil.ExecLog(sModuleInfo, "Step pass control is not implemented yet for step looping", 2)
                    else:
                        if "any" in value.lower():
                            exit_loop_and_fail["pass"][step_index] += loop_steps[step_index]
                        else:
                            exit_loop_and_fail["pass"][step_index] += get_data_set_nums(value)
                elif (row[1].strip().lower() == "optional loop control" and "fail" in value.lower()) or (row[1].strip().lower() == "optional loop settings" and re.search(r"if\s+([0-9\-\,\s]+|any)\s+fail", value.lower())):
                    if step_loop:
                        if "any" in value.lower():
                            exit_loop_and_fail["fail"] = copy.deepcopy(loop_steps)
                        else:
                            exit_loop_and_fail["fail"] = [loop_steps[i] if i in get_data_set_nums(value) else [] for i in list(range(len(loop_steps)))]
                    else:
                        if "any" in value.lower(): exit_loop_and_fail["fail"][step_index] += loop_steps[step_index]
                        else: exit_loop_and_fail["fail"][step_index] += get_data_set_nums(value)
                elif row[1].strip().lower() == "optional loop condition":
                    exit_loop_and_fail["cond"].append(row[2])
                elif row[1].strip().lower() == "optional loop settings":
                    exit_loop_and_fail["cond"].append(sanitize_deprecated_dataset(row[2]))
                else:
                    CommonUtil.ExecLog(sModuleInfo, "Wrong dataset provided for exit loop and fail", 2)
            elif row[0].strip().lower().startswith("exit loop"): # exit loop or exit loop and continue
                if not row[2].lower().startswith("if"):
                    CommonUtil.ExecLog(sModuleInfo, "'if' keyword is not provided at beginning", 3)
                    return "zeuz_failed", []
                value = row[2].strip()
                if (row[1].strip().lower() == "optional loop control" and "pass" in value.lower()) or (row[1].strip().lower() == "optional loop settings" and re.search(r"if\s+([0-9\-\,\s]+|any)\s+pass", value.lower())):
                    if step_loop:
                        CommonUtil.ExecLog(sModuleInfo, "Step pass control is not implemented yet for step looping", 2)
                    else:
                        if "any" in value.lower(): exit_loop_and_cont["pass"] += loop_steps[step_index]
                        else: exit_loop_and_cont["pass"][step_index] += get_data_set_nums(value)
                elif (row[1].strip().lower() == "optional loop control" and "fail" in value.lower()) or (row[1].strip().lower() == "optional loop settings" and re.search(r"if\s+([0-9\-\,\s]+|any)\s+fail", value.lower())):
                    if step_loop:
                        if "any" in value.lower():
                            exit_loop_and_cont["fail"] = copy.deepcopy(loop_steps)
                        else:
                            exit_loop_and_cont["fail"] = [loop_steps[i] if i in get_data_set_nums(value) else [] for i in list(range(len(loop_steps)))]
                    else:
                        if "any" in value.lower(): exit_loop_and_cont["fail"] += loop_steps[step_index]
                        else: exit_loop_and_cont["fail"][step_index] += get_data_set_nums(value)
                elif row[1].strip().lower() == "optional loop condition":
                    exit_loop_and_cont["cond"].append(row[2])
                elif row[1].strip().lower() == "optional loop settings":
                    exit_loop_and_cont["cond"].append(sanitize_deprecated_dataset(row[2]))
                else:
                    CommonUtil.ExecLog(sModuleInfo, "Wrong dataset provided for exit loop and continue", 2)
            elif row[0].strip().lower().startswith("continue to next iter"):
                if not row[2].lower().startswith("if"):
                    CommonUtil.ExecLog(sModuleInfo, "'if' keyword is not provided at beginning", 3)
                    return "zeuz_failed", []
                value = row[2].strip()
                if (row[1].strip().lower() == "optional loop control" and "pass" in value.lower()) or (row[1].strip().lower() == "optional loop settings" and re.search(r"if\s+([0-9\-\,\s]+|any)\s+pass", value.lower())):
                    if step_loop:
                        CommonUtil.ExecLog(sModuleInfo, "Step pass control is not implemented yet for step looping", 2)
                    else:
                        if "any" in value.lower(): continue_next_iter["pass"][step_index] += loop_steps[step_index]
                        else: continue_next_iter["pass"][step_index] += get_data_set_nums(value)
                elif (row[1].strip().lower() == "optional loop control" and "fail" in value.lower()) or (row[1].strip().lower() == "optional loop settings" and re.search(r"if\s+([0-9\-\,\s]+|any)\s+fail", value.lower())):
                    if step_loop:
                        if "any" in value.lower():
                            continue_next_iter["fail"] = copy.deepcopy(loop_steps)
                        else:
                            continue_next_iter["fail"] = [loop_steps[i] if i in get_data_set_nums(value) else [] for i in list(range(len(loop_steps)))]
                    else:
                        if "any" in value.lower(): continue_next_iter["fail"][step_index] += loop_steps[step_index]
                        else: continue_next_iter["fail"][step_index] += get_data_set_nums(value)
                elif row[1].strip().lower() == "optional loop condition":
                    continue_next_iter["cond"].append(row[2])
                elif row[1].strip().lower() == "optional loop settings":
                    continue_next_iter["cond"].append(sanitize_deprecated_dataset(row[2]))
                else:
                    CommonUtil.ExecLog(sModuleInfo, "Wrong dataset provided for continue to next iter", 2)

        if all([len(i) == 0 for i in loop_steps]):
            CommonUtil.ExecLog(sModuleInfo, "Loop action step data is invalid, please see action doc for more info", 3)
            return "zeuz_failed", []

        outer_skip = loop_steps[CommonUtil.current_step_sequence - 1]  # Set outer_skip when iterable = []
        for each_val in iterable:
            die = False
            cont_break = False
            sr.Set_Shared_Variables(each_varname, each_val)
            for step_cnt, each_step in enumerate(loop_steps):
                if len(each_step) == 0: continue
                inner_skip = []
                outer_skip = each_step
                CommonUtil.current_step_no = str(step_cnt+1)
                step_data = CommonUtil.all_step_dataset[step_cnt]
                step_data = common.unmask_step_data(step_data)
                step_data = common.adjust_element_parameters(step_data, supported_platforms)
                sr.Set_Shared_Variables(CommonUtil.dont_prettify_on_server[0], step_data, protected=True, pretty=False)
                sr.test_action_info = CommonUtil.all_action_info[step_cnt]
                loop_this_data_sets = loop_steps[step_cnt]
                for data_set_index in each_step:
                    if data_set_index in inner_skip:
                        continue
                    if data_set_index >= len(step_data):
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "You did not define action %s. So skipping this action index" % str(data_set_index + 1),
                            2
                        )
                        while data_set_index in loop_this_data_sets: loop_this_data_sets.remove(data_set_index)
                        outer_skip = list(set(outer_skip + [data_set_index]))
                        continue
                    elif (not step_loop and data_set_index == data_set_no) or (step_loop and step_cnt == step_index):
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "You are running a Loop action within the same Loop action. It will create infinite recursion",
                            3
                        )
                        CommonUtil.current_step_no = str(step_index + 1)
                        step_data = CommonUtil.all_step_dataset[step_index]
                        sr.Set_Shared_Variables(CommonUtil.dont_prettify_on_server[0], step_data, protected=True, pretty=False)
                        sr.test_action_info = CommonUtil.all_action_info[step_index]
                        return "zeuz_failed", outer_skip
                    # A conditional may execute the action watched by this loop.
                    # Its skip list also contains unselected branches, so only
                    # actual results can satisfy a pass/fail exit condition.
                    executed_results = {}
                    result, skip = Run_Sequential_Actions([data_set_index], executed_results=executed_results)
                    executed_results[data_set_index] = result
                    inner_skip = list(set(inner_skip + skip))
                    outer_skip = list(set(outer_skip + inner_skip))

                    if any(executed_results.get(index) == "passed" for index in exit_loop_and_cont["pass"][step_cnt]):
                        step_exit_fail_called = False
                        step_exit_pass_called = False
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Loop exit condition satisfied. A watched action passed. Exiting loop",
                            1
                        )
                        die = True
                        break
                    elif any(executed_results.get(index) == "passed" for index in exit_loop_and_fail["pass"][step_cnt]):
                        CommonUtil.ExecLog(sModuleInfo, 'Step Exit called. So failing the step. If you dont want to fail the testcase use "exit loop and continue" instead of "exit loop and fail"', 2)
                        step_exit_fail_called = True
                        step_exit_pass_called = False
                        die = True
                        break
                    elif any(executed_results.get(index) == "zeuz_failed" for index in exit_loop_and_cont["fail"][step_cnt]):
                        step_exit_fail_called = False
                        step_exit_pass_called = False
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Loop exit condition satisfied. A watched action failed. Exiting loop",
                            1
                        )
                        die = True
                        break
                    elif any(executed_results.get(index) == "zeuz_failed" for index in exit_loop_and_fail["fail"][step_cnt]):
                        CommonUtil.ExecLog(sModuleInfo, "Step Exit called. Stopping Test Step.", 1)
                        step_exit_fail_called = True
                        step_exit_pass_called = False
                        die = True
                        break
                    elif any(executed_results.get(index) == "passed" for index in continue_next_iter["pass"][step_cnt]):
                        step_exit_fail_called = False
                        step_exit_pass_called = False
                        CommonUtil.ExecLog(sModuleInfo, "A watched action passed. Continuing to next iteration.", 1)
                        cont_break = True
                        break
                    elif any(executed_results.get(index) == "zeuz_failed" for index in continue_next_iter["fail"][step_cnt]):
                        step_exit_fail_called = False
                        step_exit_pass_called = False
                        CommonUtil.ExecLog(sModuleInfo, "A watched action failed. Continuing to next iteration.", 1)
                        cont_break = True
                        break
                    # elif result == "zeuz_failed" and not step_exit_fail_called and not step_exit_pass_called:
                    #     CommonUtil.ExecLog(
                    #         sModuleInfo,
                    #         "Action %s failed. As the action is inside the loop we are continuing the test case.\n" % str(data_set_index + 1) +
                    #         "If you want to fail the test case when any action fails inside the loop then mention it in the \"exit loop and fail\" row. For example:\n" +
                    #         "(exit loop and fail, optional loop settings, if any fails)\n" +
                    #         "Or, for any particular action,\n" +
                    #         "(exit loop and fail, optional loop settings, if %s fails)" % str(data_set_index + 1),
                    #         2
                    #     )
                    if exit_loop_and_cont["cond"]:
                        if any([eval(cond.strip()[2:].strip(), sr.shared_variables) for cond in exit_loop_and_cont["cond"]]):
                            CommonUtil.ExecLog(sModuleInfo, "Loop exit condition satisfied. Exiting loop and continuing", 1)
                            die = True
                            break
                    if exit_loop_and_fail["cond"]:
                        if any([eval(cond.strip()[2:].strip(), sr.shared_variables) for cond in exit_loop_and_fail["cond"]]):
                            CommonUtil.ExecLog(sModuleInfo, 'Step Fail called. So failing the step. If you dont want to fail the testcase use "exit loop and continue" instead of "exit loop and fail"', 2)
                            step_exit_fail_called = True
                            step_exit_pass_called = False
                            die = True
                            break
                    if continue_next_iter["cond"]:
                        if any([eval(cond.strip()[2:].strip(), sr.shared_variables) for cond in continue_next_iter["cond"]]):
                            CommonUtil.ExecLog(sModuleInfo, "Condition matched. Continuing to next iteration", 1)
                            cont_break = True
                            break

                    if step_exit_fail_called or step_exit_pass_called:
                        die = True
                        break

                if die or cont_break:
                    break
            if die:
                break

        CommonUtil.ExecLog(sModuleInfo, "Loop action handled successfully", 1)
        CommonUtil.current_step_no = str(step_index + 1)
        step_data = CommonUtil.all_step_dataset[step_index]
        step_data = common.unmask_step_data(step_data)
        step_data = common.adjust_element_parameters(step_data, supported_platforms)
        sr.Set_Shared_Variables(CommonUtil.dont_prettify_on_server[0], step_data, protected=True, pretty=False)
        sr.test_action_info = CommonUtil.all_action_info[step_index]
        if step_exit_fail_called:
            return "zeuz_failed", outer_skip
        else:
            return "passed", outer_skip
    except:
        return CommonUtil.Exception_Handler(sys.exc_info()), []


@vtimed_func("SA.While_Loop_Action")
def While_Loop_Action(step_data, data_set_no):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        data_set = step_data[data_set_no]
        loop_this_data_sets = []
        passing_data_sets = []
        failing_data_sets = []
        outer_skip, inner_skip = [], []
        max_no_of_loop = 1
        operand_matching = ""
        var_name, var_value = "", ""
        deprecate_log = True
        global deprecateLog, step_exit_fail_called, step_exit_pass_called
        step_exit_fail_called = False
        step_exit_pass_called = False
        deprecateLog = True
        exit_loop_and_fail = []
        exit_loop_nd_fail_operation = False
        data_set = common.shared_variable_to_value(data_set)
        if data_set in failed_tag_list:
            return "zeuz_failed", []
        operators = ["|==|", "==", "|!=|", "|<=|", "|>=|", "|>|", "|<|", "|in|"]
        operator = ""

        for row in data_set:
            if row[0].strip().lower() == "run actions":
                loop_this_data_sets = get_data_set_nums(row[2].strip())
                outer_skip += loop_this_data_sets
            elif row[0].strip().lower() == "repeat":
                max_no_of_loop = int(sr.get_previous_response_variables_in_strings(row[2].strip()))
            elif row[0].strip().lower().startswith("exit loop"):
                if not row[2].lower().startswith("if"):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "'if' keyword is not provided at beginning",
                        3
                    )
                    return "zeuz_failed", []
                for i in operators:
                    if i in row[2]:
                        operator = i
                        break
                value = row[2].strip()
                if "pass" in value.lower() and not operator:
                    if "any" in value.lower(): passing_data_sets += loop_this_data_sets
                    else: passing_data_sets += get_data_set_nums(value)
                    if row[0].strip().lower() == "exit loop and fail":
                        if "any" in value.lower(): exit_loop_and_fail += loop_this_data_sets
                        else: exit_loop_and_fail += get_data_set_nums(value)
                elif "fail" in value.lower() and not operator:
                    if "any" in value.lower(): failing_data_sets += loop_this_data_sets
                    else: failing_data_sets += get_data_set_nums(value)
                    if row[0].strip().lower() == "exit loop and fail":
                        if "any" in value.lower(): exit_loop_and_fail += loop_this_data_sets
                        else: exit_loop_and_fail += get_data_set_nums(value)
                elif operator and "optional loop settings" in row[1].strip().lower():
                    operand_matching = row
                    if row[0].strip().lower() == "exit loop and fail":
                        exit_loop_nd_fail_operation = True
                elif "==" in value:
                    boolean_data_list = value.split("==")
                    var_name = boolean_data_list[0].split("%|")[1].split("|%")[0]
                    var_value = boolean_data_list[1].strip().lower()
                if "loop settings" == row[1].strip().lower() and deprecate_log:
                    deprecate_log = False
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Use 'optional loop settings' instead of 'loop settings' to get our updated feature. Try the simple syntax format writen in document",
                        2,
                    )
        if loop_this_data_sets == []:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Loop action step data is invalid, please see action help for more info",
                3,
            )
            return "zeuz_failed", []

        i = 0
        while i < max_no_of_loop:
            die = False
            for data_set_index in loop_this_data_sets:
                if data_set_index not in inner_skip:
                    if data_set_index >= len(step_data):
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "You did not define action %s. So skipping this action index" % str(data_set_index + 1),
                            2
                        )
                        while data_set_index in loop_this_data_sets: loop_this_data_sets.remove(data_set_index)
                        outer_skip = list(set(outer_skip + [data_set_index]))
                        continue
                    elif data_set_index == data_set_no:
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "You are running a Loop action within the same Loop action. It will create infinite recursion",
                            3
                        )
                        return "zeuz_failed", outer_skip
                    result, skip = Run_Sequential_Actions(
                        [data_set_index]
                    )  # new edit: full step data is passed. [step_data[data_set_index]])
                    # Recursively call this function until all called data sets are complete
                    inner_skip = list(set(inner_skip + skip))
                    outer_skip = list(set(outer_skip + inner_skip))
                else:
                    continue
                if result in passed_tag_list and data_set_index in passing_data_sets:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Loop exit condition satisfied. Action %s passed. Exiting loop" % str(data_set_index+1),
                        1
                    )
                    if data_set_index in exit_loop_and_fail:
                        CommonUtil.ExecLog(sModuleInfo, 'Step Exit called. So failing the step. If you dont want to fail the testcase use "exit loop and continue" instead of "exit loop and fail"', 2)
                        step_exit_fail_called = True
                        step_exit_pass_called = False
                    die = True
                    break
                elif result in failed_tag_list and data_set_index in failing_data_sets:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Loop exit condition satisfied. Action %s failed. Exiting loop" % str(data_set_index+1),
                        1
                    )
                    if data_set_index in exit_loop_and_fail:
                        CommonUtil.ExecLog(sModuleInfo, "Step Exit called. Stopping Test Step.", 1)
                        step_exit_fail_called = True
                        step_exit_pass_called = False
                    die = True
                    break
                elif result in failed_tag_list and not step_exit_fail_called and not step_exit_pass_called:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Action %s failed. As the action is inside the loop we are continuing the test case.\n" % str(data_set_index + 1) +
                        "If you want to fail the test case when any action fails inside the loop then mention it in the \"exit loop and fail\" row. For example:\n" +
                        "(exit loop and fail, optional loop settings, if any fails)\n" +
                        "Or, for any particular action,\n" +
                        "(exit loop and fail, optional loop settings, if %s fails)" % str(data_set_index + 1),
                        2
                    )
                elif operand_matching != "":
                    operand_matching_2 = operand_matching[2][3:] if operand_matching[2][2] == " " else operand_matching[2][2:]
                    data = [(operand_matching[0], "optional parameter", operand_matching_2)]
                    RandL = common.shared_variable_to_value(data)[0][2]
                    if operator == "":
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Specify an operator among |==|, |!=|, |<|, |>|, |<=|, |>=|, |in| and add a <single space> before and after the operator",
                            3,
                        )
                        return "zeuz_failed", []
                    Lvalue, Rvalue = RandL.split(operator)
                    Lvalue = Lvalue[:-1] if Lvalue[-1] == " " else Lvalue  # remove 1 space before the operator
                    Rvalue = Rvalue[1:] if Rvalue[0] == " " else Rvalue  # remove 1 space after the operator
                    Lvalue, Rvalue = CommonUtil.parse_value_into_object(Lvalue), CommonUtil.parse_value_into_object(Rvalue)
                    if eval("Lvalue %s Rvalue" % operator.strip("|")):
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Loop exit condition satisfied. Left and Right operands compared. Exiting loop",
                            1,
                        )
                        if exit_loop_nd_fail_operation:
                            CommonUtil.ExecLog(sModuleInfo, 'Step Exit called. So failing the step. If you dont want to fail the testcase use "exit loop and continue" instead of "exit loop and fail"', 2)
                            step_exit_fail_called = True
                            step_exit_pass_called = False
                        die = True
                        break
                elif var_name != "" and sr.Test_Shared_Variables(var_name):
                    shared_variable_value = str(sr.Get_Shared_Variables(var_name)).strip().lower()
                    if (shared_variable_value == var_value):
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Loop exit condition satisfied. Left and Right operands matched. Exiting loop",
                            1,
                        )
                        die = True
                        break
                if step_exit_fail_called or step_exit_pass_called:
                    die = True
                    break
            if die:
                break
            i += 1

        CommonUtil.ExecLog(sModuleInfo, "Loop action handled successfully", 1)
        if step_exit_fail_called:
            return "zeuz_failed", outer_skip
        else:
            return "passed", outer_skip
    except:
        return CommonUtil.Exception_Handler(sys.exc_info()), []


def ticker_linear_shape(seconds, callable, *args, **kwargs):
    while seconds > 0:
        callable(*args, **kwargs)
        time.sleep(1)
        seconds -= 1


@vtimed_func("SA.Sequential_Actions")
def Sequential_Actions(
    step_data,
    test_action_info,
    debug_actions=None,
):
    try:
        with vtimed("SA.Sequential_Actions.prep"):
            step_data = common.unmask_step_data(step_data)
            step_data = common.adjust_element_parameters(step_data, supported_platforms)  # Parse any mobile platform related fields
            if step_data in failed_tag_list:
                return "zeuz_failed"
            if common.verify_step_data(step_data) in failed_tag_list:
                return "zeuz_failed"  # Verify step data is in correct format
    except:
        return CommonUtil.Exception_Handler(sys.exc_info(), None, "Error during Sequential Actions startup")

    sr.Set_Shared_Variables(CommonUtil.dont_prettify_on_server[0], step_data, protected=True, pretty=False)
    # sr.Set_Shared_Variables("test_action_info", test_action_info, protected=True, print_variable=False)
    sr.test_action_info = test_action_info

    try:
        result, _ = Run_Sequential_Actions([], debug_actions)
        return result
    finally:
        _flush_step_logs()


def Run_Sequential_Actions(
    data_set_list=None, debug_actions=None, executed_results=None
):  # data_set_no will used in recursive conditional action call
    if data_set_list is None:
        data_set_list = []
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        result = "passed"  # Initialize result = passed so if all actions are disabled it passes
        skip = []  # List of data set numbers that have been processed, and need to be skipped, so they are not processed again
        skip_for_loop = []

        step_data = sr.Get_Shared_Variables(CommonUtil.dont_prettify_on_server[0])
        # test_action_info = sr.Get_Shared_Variables("test_action_info")
        test_action_info = sr.test_action_info
        if step_data in failed_tag_list:
            CommonUtil.ExecLog(sModuleInfo, "Internal Error: Step Data not set in shared variable", 3)
            return "zeuz_failed", skip_for_loop
        if data_set_list == []:  # run the full step data
            for i in range(len(step_data)):
                if debug_actions:
                    if (i + 1) in debug_actions:
                        data_set_list.append(i)
                else:
                    data_set_list.append(i)

        if len(data_set_list) == 0 and CommonUtil.debug_status and not sr.Test_Shared_Variables("selenium_driver") and ConfigModule.get_config_value("Inspector", "ai_plugin").strip().lower() in CommonUtil.affirmative_words:
            return Action_Handler([["browser", "selenium action", "browser"]], ["browser", "selenium action", "browser"]), []

        for dataset_cnt in data_set_list:  # For each data set within step data
            data_set = step_data[dataset_cnt]  # Save data set to variable
            if test_action_info:
                Action_name = ": '" + test_action_info[dataset_cnt]["Action name"] + "'"
                Action_disabled = test_action_info[dataset_cnt]["Action disabled"]
                CommonUtil.current_action_no = str(dataset_cnt + 1)
                CommonUtil.current_action_name = test_action_info[dataset_cnt]["Action name"]
            else:
                Action_name = ""
                Action_disabled = False
            if Action_disabled:
                _color = "cyan"
                title = "Disabled %s, STEP-%s, ACTION-%d%s" % (CommonUtil.current_tc_no, CommonUtil.current_step_no, dataset_cnt + 1, Action_name)
                table = Table(border_style=_color, box=SQUARE)
                table.add_column(title, justify="center", max_width=70)
                print()
                rich_print(table)
                CommonUtil.ExecLog(
                    "",
                    "\n********** Disabling %s, STEP-%s, ACTION-%d%s **********\n"
                    % (CommonUtil.current_tc_no, CommonUtil.current_step_no, dataset_cnt + 1, Action_name),
                    4, print_Execlog=False
                )
                continue
            elif dataset_cnt in skip:
                continue  # If this data set is in the skip list, do not process it
            elif not CommonUtil.performance_testing:
                _color = "cyan"
                title = ":notebook: Starting %s, STEP-%s, ACTION-%d%s :notebook:" % (CommonUtil.current_tc_no, CommonUtil.current_step_no, dataset_cnt + 1, Action_name)
                table = Table(border_style=_color, title=title, box=SQUARE, min_width=len(title)-10, width=70)
                table.add_column("Field", justify="left", max_width=20)
                table.add_column("Sub-field", justify="left", max_width=15)
                table.add_column("Value", justify="left", max_width=35)

                data_set_to_print = sr.Hide_Secretive_Text(text_value=data_set)
                for row in data_set_to_print:
                    table.add_row(*row, style=_color)
                print()
                rich_print(table)

                CommonUtil.ExecLog(
                    "",
                    "\n********** Starting %s, STEP-%s, ACTION-%d%s **********\n"
                    % (CommonUtil.current_tc_no, CommonUtil.current_step_no, dataset_cnt + 1, Action_name),
                    4,
                    print_Execlog=False
                )  # Offset by one to make it look proper

            for row in data_set:  # For each row of the data set
                action_name = row[1]  # Get Sub-Field

                # Don't process these suport items right now, but also don't fail
                if sub_field_match(action_name.lower().strip()) and "custom" not in action_name:
                    continue

                elif "lorust performance action" in action_name:
                    # CommonUtil.load_testing = True
                    result, skip = lorust_performance_action_handler(
                        data_set, # type: ignore
                        step_data, # type: ignore
                    )
                    # CommonUtil.perf_test_perf = perf_result
                    # CommonUtil.load_testing = False

                elif "performance action" in action_name:
                    handler = (time_base_performance_action_handler if "time base" in action_name
                               else performance_action_handler)
                    previous = CommonUtil.load_testing
                    CommonUtil.load_testing = True
                    batch = _PerformanceBatch()
                    try:
                        result, skip, perf_result = handler(
                            data_set, batch, CommonUtil.get_timestamp
                        )
                        CommonUtil.perf_test_perf = perf_result
                    finally:
                        batch.end()
                        CommonUtil.load_testing = previous
                    if batch.failed_cleanup.is_set():
                        result = "zeuz_failed"

                # If middle column == bypass action, store the data set for later use if needed
                elif "bypass action" in action_name:
                    CommonUtil.ExecLog(sModuleInfo, "Bypass action found, storing data set for later use", 1)
                    global bypass_data_set, bypass_row
                    bypass_data_set.append(data_set)  # Save this data set - see "action" if block below for further processing
                    bypass_row.append(row)
                    result = "passed"

                # If middle column = action, call action handler, but always return a pass
                elif "optional action" in action_name:
                    result = Action_Handler(data_set, row)  # Pass data set, and action_name to action handler
                    if result == "zeuz_failed":
                        CommonUtil.ExecLog(sModuleInfo, "Optional action failed. Returning pass anyway", 2)
                    result = "passed"
                    if executed_results is not None:
                        executed_results[dataset_cnt] = result

                # If middle column = conditional action, evaluate data set
                elif "conditional action" in action_name or "if else" in action_name:
                    if action_name.lower().strip() == "windows conditional action":
                        result, to_skip = Conditional_Action_Handler(step_data, dataset_cnt, executed_results=executed_results)
                        if executed_results is not None:
                            executed_results[dataset_cnt] = result
                        skip += to_skip
                        skip_for_loop += to_skip
                        if result in failed_tag_list:
                            CommonUtil.ExecLog(sModuleInfo, "Returned result from Conditional Action Failed", 3)
                            return result, skip_for_loop
                        break


                    elif action_name.lower().strip() != "conditional action" and action_name.lower().strip() != "if else":
                        # old style conditional action
                        result, to_skip = Conditional_Action_Handler(step_data, dataset_cnt, executed_results=executed_results)
                        if executed_results is not None:
                            executed_results[dataset_cnt] = result
                        skip += to_skip
                        skip_for_loop += to_skip
                        if result in failed_tag_list:
                            CommonUtil.ExecLog(sModuleInfo, "Returned result from Conditional Action Failed", 3)
                            return result, skip_for_loop
                        break

                    else:
                        result, to_skip = If_else_action(step_data, dataset_cnt, executed_results=executed_results)
                        if executed_results is not None:
                            executed_results[dataset_cnt] = result
                        skip += to_skip
                        skip_for_loop += to_skip
                        if result in failed_tag_list:
                            CommonUtil.ExecLog(sModuleInfo, "Returned result from Conditional Action Failed", 3)
                            return result, skip_for_loop
                        break

                # Simulate a while/for loop with the specified data sets
                elif "loop action" in action_name:
                    if action_name.lower().strip() == "for loop action":
                        result, skip_for_loop = for_loop_action(step_data, dataset_cnt)
                        skip = list(set(skip + skip_for_loop))
                        if result in failed_tag_list:
                            return "zeuz_failed", skip_for_loop
                        break
                    elif action_name.lower().strip() not in ("while loop action", "for loop action"):
                        # old style loop action
                        # CommonUtil.ExecLog(sModuleInfo,"Old style loop action found. This will not be supported in 2020, please replace them with new loop actions",2)
                        result, skip_for_loop = Loop_Action_Handler(data_set, row, dataset_cnt)
                        skip = skip_for_loop

                        position_of_loop_action = dataset_cnt
                        set_of_actions_after_loop = range(position_of_loop_action + 1, len(step_data))  # Collecting actions following the first loop action
                        for follow_cnt in set_of_actions_after_loop:
                            for follow_row in step_data[follow_cnt]:
                                if "loop action" in follow_row[1]:  # Check if the action following the first loop in the set is a loop action
                                    if str(follow_cnt + 1) in row[2]:  # Check if this loop is being called by the first loop. Done to avoid skipping actions of loops in the step that are located after and outside of the first loop.
                                        for a in follow_row[2].strip(" nested ").strip(" - ").split(","):
                                            skip.append(int(a) - 1)
                                elif "conditional action" in follow_row[1]:  # Check if the action following the first loop in the set is a conditional action
                                    if str(follow_cnt + 1) in row[2]:  # Check if this conditional is being called by the first loop. Done to avoid skipping actions of conditional actions in the step that are located after and outside of the first loop.
                                        for a in follow_row[2].strip(" nested ").strip(" - ").split(","):
                                            skip.append(int(a) - 1)

                        """
                        nested_action_skip = []  # skipping the steps that are nested  , we do not want to run them sequencially later
                        for row in data_set:
                            if row[0].lower() == 'nested action':
                                a = map(int, row[2].split(","))
                                for i in a:
                                    nested_action_skip.append(int(i) - 1)  # converting to index format by decreasing by 1 and converting string to number
                        skip = skip + nested_action_skip  #appending the nested actions to skip list  after the loop finish
                        """

                        if result in failed_tag_list:
                            return "zeuz_failed", skip_for_loop
                elif "loop" in action_name:
                    if "while" in action_name.lower():
                        result, skip_for_loop = While_Loop_Action(step_data, dataset_cnt)
                    skip = list(set(skip + skip_for_loop))
                    if result in failed_tag_list:
                        return "zeuz_failed", skip_for_loop
                    break

                # Special custom functions can be executed in a specified file
                elif "custom" in action_name:
                    CommonUtil.ExecLog(sModuleInfo, "Custom Action Start", 2)
                    if row[0].lower().strip() == "file":  # User specified file to run from (only needed once)
                        # Try to find the image file
                        custom_file_name = row[2].strip()
                        if custom_file_name not in file_attachment and os.path.exists(custom_file_name) == False:
                            CommonUtil.ExecLog(
                                sModuleInfo,
                                "Could not find file attachment called %s, and could not find it locally"
                                % custom_file_name,
                                3,
                            )
                            return "zeuz_failed", skip_for_loop
                        if custom_file_name in file_attachment:
                            custom_file_name = file_attachment[custom_file_name]  # In file is an attachment, get the full path

                        # Import the module
                        from imp import load_source

                        try:
                            global custom_module  # Need to remember this value between Test Steps
                            custom_mod_name = os.path.splitext(os.path.basename(custom_file_name))[0]
                            custom_module = load_source(custom_mod_name, custom_file_name)  # Load module user specified
                            CommonUtil.ExecLog(sModuleInfo, "Import successful", 1)
                            result = "passed"
                        except:
                            CommonUtil.ExecLog(
                                sModuleInfo,
                                "Error occurred while importing: %s. It may have a compile error or an import naming issue"
                                % custom_file_name,
                                3,
                            )
                            return "zeuz_failed", skip_for_loop

                    elif custom_module != "":
                        # If custom module is set, then we are good to use it
                        # User specified filename already and it's imported, so we can move ahead with executing functions
                        custom_var = ""
                        custom_function = row[0].strip().replace("()", "").replace(" ", "")  # Function name, can't have brackets
                        if "=" in custom_function:
                            custom_var, custom_function = custom_function.split("=")  # If shared variable name included with function, separate them
                        custom_params = row[2].strip().replace("'", "'")   # Escape single quotes in the parameters
                        try:
                            custom_output = ""
                            exec("custom_output = custom_module.%s(%s)" % (custom_function, custom_params))   # Execute the function from the custom module
                            if custom_output != "":
                                sr.Set_Shared_Variables(custom_var, custom_output)  # Save output to user specified shared variable name
                            CommonUtil.ExecLog(sModuleInfo, "Function executed successfully: %s" % str(custom_output), 1)
                            result = "passed"
                        except Exception as e:
                            CommonUtil.ExecLog(sModuleInfo, "Failed to execute function %s from the custom module: %s" % (custom_module, e), 3)
                            return "zeuz_failed", skip_for_loop

                    else:  # Function executed but user didn't specify the file to import
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "No Python file specified for custom function execution. Expected a Data Set in the format of: 'file', 'custom', 'directory/filename'",
                            3,
                        )
                        return "zeuz_failed", skip_for_loop

                # If middle column = action, call action handler
                elif "action" in action_name:  # Must be last, since it's a single word that also exists in other action types
                    result = Action_Handler(data_set, row)  # Pass data set, and action_name to action handler
                    if executed_results is not None:
                        executed_results[dataset_cnt] = result
                    if row[0].lower().strip() in ("step exit", "testcase exit"):
                        global step_exit_fail_called, step_exit_pass_called
                        CommonUtil.ExecLog(sModuleInfo, f"{row[0].lower().strip()} Exit called. Stopping Test Step.", 1)
                        if result == "zeuz_failed":
                            step_exit_fail_called = True
                        else:
                            step_exit_pass_called = True
                        skip_all = [i for i in range(len(step_data))]
                        return result, skip_all

                    # Check if user wants to store the result for later use
                    stored = False
                    for r in data_set:
                        if r[0].lower().strip() == "store" and r[1].lower().strip() == "result":  # If Field = store and Sub-Field = result
                            CommonUtil.ExecLog(sModuleInfo, "Storing result for later use. Will not exit if action failed: %s" % result, 1)
                            sr.Set_Shared_Variables(r[2].strip(), result)  # Use the Value as the shared variable name, and save the result
                            stored = True  # In the case of a failed result, skip the return that comes after this

                    # Check result of action handler and use bypass action if specified
                    if stored == False and result in failed_tag_list:
                        if (bypass_data_set != []):  # User specified a bypass action, so let's try it before we fail
                            action_module = [x for x in loaded_modules if str(x) in str(row[1])]  # Save module for the original action
                            for i in range(len(bypass_data_set)):
                                bypass_module = [x for x in loaded_modules if str(x) in str(bypass_row[i][1])]  # Save module for the bypass action
                                if action_module != bypass_module:
                                    CommonUtil.ExecLog(sModuleInfo, "Skipping bypass #%d because it's not the same module" % (i + 1), 1)
                                    continue

                                CommonUtil.ExecLog(sModuleInfo, "Action failed. Trying bypass #%d" % (i + 1), 1)
                                result = Action_Handler(bypass_data_set[i], bypass_row[i])
                                if result in failed_tag_list:  # This also failed, so chances are first failure was real
                                    continue  # Try the next bypass, if any
                                else:  # Bypass passed, which indicates there was something blocking the element in the first place
                                    CommonUtil.ExecLog(sModuleInfo, "Bypass passed. Retrying original action", 1)
                                    result = Action_Handler(data_set, row)  # Retry failed original data set
                                    if executed_results is not None:
                                        executed_results[dataset_cnt] = result
                                    if result in failed_tag_list:  # Still a failure, give up
                                        return "zeuz_failed", skip_for_loop
                                    break  # No need to process more bypasses
                            if result in failed_tag_list:  # All bypass actions failed
                                CommonUtil.ExecLog(sModuleInfo, "All bypass actions failed", 3)
                                return "zeuz_failed", skip_for_loop
                        else:  # Yup, it's a failure, and no bypass specified
                            return "zeuz_failed", skip_for_loop

                # Middle column not listed above, so data set is wrong
                else:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "The sub-field information is incorrect. Please provide accurate information on the data set(s).",
                        3,
                    )
                    return "zeuz_failed", skip_for_loop

        # No failures, return result
        return result, skip_for_loop

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@vtimed_func("SA.Loop_Action_Handler")
def Loop_Action_Handler(data, row, dataset_cnt):
    """ Performs a sub-set of the data set in a loop, similar to a for or while loop """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(
        sModuleInfo,
        "This action is deprecated and will be removed later on. Please use our more improved and simpler \"Loop through a list\" action",
        2
    )

    try:
        skip = []
        result = True
        nested_loop = False
        nested_double = False
        max_retry = 50  # wil search for any element this amount of time in while loop
        loop_method = None
        ### Create sub-set of step data that we will send to SA for processing
        try:
            if str(row[2]).strip().startswith("nested"):
                nested_loop = True
                row = (row[0], row[1], str(row[2]).split("-")[1])
            elif str(row[2]).strip().startswith("double nested"):
                nested_loop = True
                nested_double = True
                row = (row[0], row[1], str(row[2]).split("-")[1])
            sets = list(
                map(int, row[2].replace(" ", "").split(","))
            )  # Save data sets to loop
            sets = [x - 1 for x in sets]  # Convert data set numbers to array friendly
            new_step_data = []
            for i in sets:
                new_step_data.append(i)  # Create new sub-set with indexes of data sets
        except Exception as e:
            print(e)
            CommonUtil.ExecLog(
                sModuleInfo,
                "Loop format incorrect in Value field. Expected list of data sets. Eg: '2,3,4'",
                3,
            )
            return "zeuz_failed", skip

        ### Determine loop type
        # Current types: Loop N times || Loop until Data_set #N = true/false
        try:  # Format of Field: true/false/pass/fail NUMBER - Eg: true 2 - If second data set results in true/pass, then stop loop
            loop_type, action_result = (
                row[0].lower().replace(",", " ").replace("  ", " ").split(" ")
            )  # True/False that we want to monitor as the result, and data set number to base output on
            action_result = (
                int(action_result) - 1
            )  # Bring user specified data set number into array format
            action_result = (
                action_result - dataset_cnt - 1
            )  # Calculate data set number of this data set in the new sub-set. -1 Because we are currently on the loop action, and this data set is not included in the sub-set
            if loop_type in passed_tag_list:
                loop_type = "passed"
            elif loop_type in failed_tag_list:
                loop_type = "zeuz_failed"
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Loop format incorrect in Field field. Expected Field to contain 'true/false number'. Eg: true 2",
                    3,
                )
                return "zeuz_failed", skip
            loop_len = 0  # Not used
            loop_method = "exit_on_dataset"
        except:
            try:  # Format of Field: NUMBER - Number of times to run, regardless of result
                loop_len = int(row[0])  # Number of times to loop
                loop_type = ""  # Must be blank
                action_result = ""  # Not used
                loop_method = "exact"
            except:
                try:
                    tmp = (
                        row[0].replace("%", "").replace("|", "").strip()
                    )  # Get shared variable name
                    tmp, action_result = tmp.replace(" ", "").split(
                        ","
                    )  # Split list var with var user wants to store iterations in
                    if sr.Test_Shared_Variables(
                        tmp
                    ):  # User provided a shared variable, which should be a list that we can loop through
                        loop_type = sr.Get_Shared_Variables(
                            tmp
                        )  # Retrieved shared variable value
                        loop_len = len(
                            loop_type
                        )  # Number of list items to cycle through

                        for r in data:
                            if r[0] == "repeat":
                                loop_len = int(str(r[2]).strip())

                        if loop_len == 0:
                            return "passed", skip
                        if action_result == "dictionary":
                            loop_method = "dict"
                            flat_list = (
                                []
                            )  # CONVERT dict to list of (k,v) tuple so that can be indexed easily
                            for key in loop_type:
                                flat_list.append((key, loop_type[key]))
                            loop_type = flat_list
                        else:
                            loop_method = "list"

                        if type(loop_type) not in (list, str):
                            CommonUtil.ExecLog(
                                sModuleInfo,
                                "Shared Variable found for Loop action, but is not in list/str format, which is required.",
                                3,
                            )
                            return "zeuz_failed"
                    else:
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Could not find a valid loop format in the Field field. Valid formats: 'true/false number', 'number', 'shared variable name'",
                            3,
                        )
                        return "zeuz_failed"
                except:
                    try:
                        true_or_false = (
                            str(row[0]).lower().strip()
                        )  # Number of times to loop
                        loop_type = ""  # Must be blank
                        action_result = ""  # Not used
                        if true_or_false.startswith("true"):
                            loop_method = "boolean"
                            loop_bool = True
                            try:
                                if "-" in true_or_false:
                                    max_retry = int(true_or_false.split("-")[1].strip())
                            except:
                                pass
                        elif true_or_false.startswith("false"):
                            loop_method = "boolean"
                            loop_bool = False
                            try:
                                if "-" in true_or_false:
                                    max_retry = int(true_or_false.split("-")[1].strip())
                            except:
                                pass
                        else:
                            CommonUtil.ExecLog(
                                sModuleInfo,
                                "Could not find a valid loop format in the Field field. Valid formats: 'true/false number', 'number', 'shared variable name'",
                                3,
                            )
                            return "zeuz_failed", skip
                    except:
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Could not find a valid loop format in the Field field. Valid formats: 'true/false number', 'number', 'shared variable name'",
                            3,
                        )

        def build_subset(new_step_data):
            result = Run_Sequential_Actions(new_step_data)
            if result in passed_tag_list or (
                type(result) == tuple and result[0] in passed_tag_list
            ):
                result = (
                    "passed"  # Make sure the result matches the string we set above
                )
            else:
                global load_testing
                if load_testing:
                    loop_result_for_load_testing = False
                result = "zeuz_failed"
            return result

        ### Send sub-set to SA until we get our desired value or number of loops
        sub_set_cnt = 1  # Used in counting number of loops
        die = False  # Used to exit parent while loop

        global load_testing
        load_testing = False
        CommonUtil.load_testing = False
        normal_wait_time = 0
        total_time = 0
        distribution = []
        load_testing_interval = 0
        total_thread = 10

        if len(data) > 1 and loop_method == "exact":
            try:
                load_testing = True
                CommonUtil.load_testing = True
                CommonUtil.performance_report = {"data": [], "individual_stats": {"slowest": 0, "fastest": float("inf")}, "status_counts": {}}
                total_range = 0
                total_percentage = 0
                for r in data:
                    if str(r[0]) == "total time":
                        total_time = int(str(r[2]).strip())
                    elif str(r[0]) == "total thread":
                        total_thread = int(str(r[2]).strip())
                    elif str(r[0]) == "show logs":
                        show_log_setting = str(r[2])
                        if show_log_setting in passed_tag_list:
                            CommonUtil.load_testing = False
                    elif str(r[0]) == "range":
                        l = str(r[2]).split(",")
                        start = int(l[0].split("-")[0].strip())
                        end = int(l[0].split("-")[1].strip())
                        percentage = int(l[1].strip())

                        if percentage > 100:
                            CommonUtil.ExecLog(
                                sModuleInfo,
                                "Step data for load testing is incorrect, range percentage can't be greater than 100",
                                3,
                                force_write=True,
                            )
                            return "zeuz_failed"

                        if start > total_time or end > total_time:
                            CommonUtil.ExecLog(
                                sModuleInfo,
                                "Step data for load testing is incorrect, range start or end time can't be greater than total time",
                                3,
                                force_write=True,
                            )
                            return "zeuz_failed"

                        distribution.append([start, end, percentage])

                        total_percentage += percentage
                        total_range += end - start

                if total_percentage > 100:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Step data for load testing is incorrect, total percentage of all ranges can't be greater than 100",
                        3,
                        force_write=True,
                    )
                    return "zeuz_failed"

                # initialize thread pool
                if total_thread > 10:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Please use 'total thread' value with less or equal to 10",
                        3,
                        force_write=True,
                    )
                    return "zeuz_failed"

                global thread_pool
                thread_pool = ThreadPoolExecutor(max_workers=total_thread)

                total_loop = loop_len

                if total_percentage != 100:
                    normal_wait_time = ((total_time - total_range) * 1.0) / (
                        total_loop * (100 - total_percentage) / 100.0
                    )
                else:
                    normal_wait_time = 0

                handled = 0
                last_time = 0

                i = 0
                while i < len(distribution):
                    start = distribution[i][0]
                    end = distribution[i][1]
                    percentage = distribution[i][2]
                    wait_time = ((end - start) * 1.0) / (
                        total_loop * percentage / 100.0
                    )

                    if distribution[i][0] != last_time:
                        if normal_wait_time == 0:
                            in_this_range = 0
                        else:
                            in_this_range = int((start - last_time) / normal_wait_time)
                        distribution.insert(
                            i, [handled, handled + in_this_range, normal_wait_time]
                        )
                        handled += in_this_range
                        i += 1

                    distribution[i][2] = wait_time
                    distribution[i][0] = handled
                    loop_in_this_range = int(total_loop * percentage / 100.0)
                    distribution[i][1] = handled + loop_in_this_range
                    last_time = end

                    handled += loop_in_this_range

                    i += 1

            except:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Step data for load testing is incorrect, correct format is START-END,"
                    "PERCENTAGE.. like 10-15,20.. That means between 10 to 15 second we "
                    "will iterate 20% of the loop",
                    3,
                    force_write=True,
                )
                return "zeuz_failed"

        inside_interval = False
        load_testing_count = -1

        performance_start_time = datetime.fromtimestamp(time.time(), tz=pytz.UTC).strftime("%Y-%m-%d %H:%M:%S")
        performance_start_counter = time.perf_counter()
        while True:  # We control the new sub-set of the step data, so we can examine the output
            CommonUtil.ExecLog(sModuleInfo, "Loop action #%d" % sub_set_cnt, 1)

            if loop_method == "exit_on_dataset":
                for ndc in range(len(new_step_data)):
                    # Build the sub-set and execute
                    result = build_subset([new_step_data[ndc]])
                    if result in failed_tag_list:
                        return result, skip

                    # Check if we should exit now or keep going
                    if ndc == action_result and result == loop_type:
                        # If this data set that just returned is the one that we are watching AND it returned the result we want, then exit the loop
                        skip = sets  # Tell SA to skip these data sets that were in the loop once it picks up processing normally
                        die = True  # Exit while loop
                        break  # Stop processing sub-sets
                if die:
                    break  # Stop processing this while loop, and go back to regular SA

            elif loop_method == "exact":
                for ndc in range(len(new_step_data)):  # For each data set in the sub-set
                    # Build the sub-set and execute
                    if load_testing:
                        thread_pool.submit(build_subset, [new_step_data[ndc]])
                        if not loop_result_for_load_testing:
                            CommonUtil.load_testing = False
                            return result, skip
                    else:
                        result = build_subset([new_step_data[ndc]])
                        if result in failed_tag_list:
                            CommonUtil.load_testing = False
                            return result, skip

                # Check if we hit our set number of loops
                if sub_set_cnt >= loop_len:
                    # If we hit out desired number of loops for this loop type, then exit
                    skip = sets  # Tell SA to skip these data sets that were in the loop once it picks up processing normally
                    break  # Stop processing sub-sets and exit while loop

            elif loop_method == "list":
                sr.Set_Shared_Variables(
                    action_result, loop_type[sub_set_cnt - 1]
                )  # Store list element into shared variable name user provided. Their step data should do what they want with it
                list_value = loop_type[sub_set_cnt - 1]
                if nested_loop:
                    i = 0
                    for each in list_value:
                        sr.Set_Shared_Variables(action_result + "_" + str(i), each)
                        i += 1

                for ndc in range(
                    len(new_step_data)
                ):  # For each data set in the sub-set
                    # Build the sub-set and execute
                    result = build_subset(
                        [new_step_data[ndc]]
                    )  # the dataset was conditional then break
                    if result in failed_tag_list:
                        return result, skip
                    if nested_double:
                        break

                # Check if we have processed all the list variables
                if sub_set_cnt >= loop_len:
                    skip = sets  # Tell SA to skip these data sets that were in the loop once it picks up processing normally
                    break  # Stop processing sub-sets and exit while loop

            elif loop_method == "dict":
                sr.Set_Shared_Variables("dict_key", loop_type[sub_set_cnt - 1][0])
                sr.Set_Shared_Variables(
                    "dict_value", loop_type[sub_set_cnt - 1][1]
                )  # Store list element into shared variable name user provided. Their step data should do what they want with it
                dict_value = loop_type[sub_set_cnt - 1][1]

                if nested_loop:
                    for k in dict_value:
                        sr.Set_Shared_Variables(k, dict_value[k])

                for ndc in range(
                    len(new_step_data)
                ):  # For each data set in the sub-set
                    # Build the sub-set and execute
                    result = build_subset([new_step_data[ndc]])
                    if result in failed_tag_list:
                        return result, skip
                    if nested_double:
                        break

                # Check if we have processed all the list variables
                if sub_set_cnt >= loop_len:
                    skip = sets  # Tell SA to skip these data sets that were in the loop once it picks up processing normally
                    break  # Stop processing sub-sets and exit while loop
            elif loop_method == "boolean":
                die = False
                combined_result = True
                for ndc in range(len(new_step_data)):
                    # For each data set in the sub-set
                    # Build the sub-set and execute
                    result = build_subset([new_step_data[ndc]])

                    if result in passed_tag_list:
                        combined_result = combined_result and True
                    else:
                        combined_result = combined_result and False

                    if loop_bool == True and not combined_result:
                        die = True
                        break

                    if (
                        ndc == len(new_step_data) - 1
                        and loop_bool == False
                        and combined_result
                    ):
                        die = True
                        break

                if die:
                    break

                # Check if we hit our max retry limit
                if (
                    sub_set_cnt >= max_retry
                ):  # If we hit out desired number of loops for this loop type, then exit
                    skip = sets  # Tell SA to skip these data sets that were in the loop once it picks up processing normally
                    break  # Stop processing sub-sets and exit while loop
            sub_set_cnt += 1  # Used for numerical loops only, keep track of how many times we've looped the sub-set

            # for load testing put wait here to achieve desired distribution
            if load_testing:
                load_testing_count += 1
                if inside_interval:
                    if load_testing_count < distribution[load_testing_interval][1]:  # current interval running
                        time.sleep(distribution[load_testing_interval][2])
                        # print "sleeping %f"%distribution[load_testing_interval][2]
                        continue
                    else:  # current interval finished
                        load_testing_interval += 1
                        inside_interval = False

                # all special ranges finished or elapsed time is less than the next range then use normal wait time
                if load_testing_interval >= len(distribution):
                    time.sleep(normal_wait_time)
                    # print "sleeping %f" % normal_wait_time
                elif load_testing_count < distribution[load_testing_interval][0]:
                    time.sleep(normal_wait_time)
                    # print "sleeping %f" % normal_wait_time
                else:  # new interval needs to be started
                    inside_interval = True
                    time.sleep(distribution[load_testing_interval][2])
                    # print "sleeping %f" % distribution[load_testing_interval][2]

        if load_testing:
            thread_pool.shutdown()

            performance_end_time = datetime.fromtimestamp(time.time(), tz=pytz.UTC).strftime("%Y-%m-%d %H:%M:%S")
            performance_end_counter = time.perf_counter()
            performance_duration = round(performance_end_counter-performance_start_counter, 6)

            CommonUtil.performance_report["loops"] = loop_len
            CommonUtil.performance_report["start_time"] = performance_start_time
            CommonUtil.performance_report["end_time"] = performance_end_time
            CommonUtil.performance_report["runtime_in_sec"] = performance_duration

            total_runtime = 0.0
            for each_data in CommonUtil.performance_report["data"]:
                total_runtime += each_data["runtime"]

            CommonUtil.performance_report["individual_stats"]["average"] = total_runtime/loop_len
            CommonUtil.performance_report["requests/sec"] = loop_len/performance_duration

            CommonUtil.ExecLog(sModuleInfo, "Loop iterated %d times successfully" % sub_set_cnt, 1, force_write=True)
            report_path = os.path.join(
                ConfigModule.get_config_value("sectionOne", "performance_report", temp_ini_file),
                "Action_" + str(dataset_cnt+1) + ".json"
            )
            with open(report_path, "w") as f:
                json.dump(CommonUtil.performance_report, f, indent=2)
            sr.Set_Shared_Variables("performance_report", CommonUtil.performance_report)

        CommonUtil.load_testing = False
        return result, skip
    except Exception as e:
        CommonUtil.load_testing = False
        return CommonUtil.Exception_Handler(sys.exc_info())


@vtimed_func("SA.Conditional_Action_Handler")
def Conditional_Action_Handler(step_data, dataset_cnt, executed_results=None):
    """ Process conditional actions, called only by Sequential_Actions() """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    # Get module and dynamically load it
    # module = row[1].split(" ")[0]
    module = ""
    # load_sa_modules(module)
    log_msg = ""
    # Convert any shared variables into their strings
    data_set = step_data[dataset_cnt]
    data_set = common.shared_variable_to_value(data_set)
    if data_set in failed_tag_list:
        return "zeuz_failed", []

    global step_exit_fail_called, step_exit_pass_called
    step_exit_pass_called = False
    step_exit_fail_called = False

    # Test if data set contains the recall line, and if so, get the saved result from the previous action
    try:
        stored = False
        for left, mid, right in data_set:
            left = left.lower()
            mid = mid.lower()
            if "recall" in left and "result" in mid:  # If Field = recall and Sub-Field = result
                CommonUtil.ExecLog(sModuleInfo, "Recalled result: %s" % right, 1)
                stored = True
                result = right  # Retrieve the saved result (already converted from shared variable)
            elif "conditional action" in mid:
                module = _route_playwright_action("", mid.strip(), data_set).split()[0]
                actions_for_true = get_data_set_nums(right)
        load_sa_modules(module)

    except:
        errMsg = "Error reading stored result. Perhaps it was not stored, or you failed to include the store result line in your previous action"
        return CommonUtil.Exception_Handler(sys.exc_info(), None, errMsg), []

    # if not stored:  # Just to be clear, we can't to log that we are using the old method
    #     CommonUtil.ExecLog(
    #         sModuleInfo,
    #         "Could not find the recall result row. It's either missing or misspelled. Trying in different method",
    #         2,
    #     )

    if stored:  # Use saved result from previous data set
        CommonUtil.ExecLog(
            sModuleInfo,
            "The action has been deprecated and will be removed at a later period.\n" +
            "Try our other action 'if else'",
            2)
        if result in failed_tag_list:  # Check result from previous action
            logic_decision = False
        else:  # Passed / Skipped
            logic_decision = True

    # *** Old method of conditional actions in the if statements below. Only kept for backwards compatibility *** #

    elif module in ("appium", "selenium", "playwright"):
        try:
            wait = 10
            for left, mid, right in data_set:
                mid = mid.lower()
                left = left.lower()
                if "optional parameter" in mid and "wait" in left:
                    wait = float(right.strip())

            Element = _run_action_with_timeout(
                _get_conditional_element, (data_set, module, wait)
            )
            if Element in failed_tag_list:
                CommonUtil.ExecLog(sModuleInfo, "Conditional Actions could not find the element", 3)
                logic_decision = False
                log_msg += "Element is not found\n"
            else:
                logic_decision = True
                log_msg += "Element is found\n"

        except:  # Element doesn't exist, proceed with the step data following the fail/false path
            CommonUtil.ExecLog(sModuleInfo, "Conditional Actions could not find the element", 3)
            logic_decision = False
            log_msg += "Element is not found\n"

    elif module == "windows":
        try:
            from Framework.Built_In_Automation.Desktop.Windows import BuiltInFunctions
            wait = 10
            for left, mid, right in data_set:
                mid = mid.lower()
                left = left.lower()
                if "optional parameter" in mid and "wait" in left:
                    wait = float(right.strip())

            start_time = time.time()
            end_time = start_time + wait
            while True:
                Element = BuiltInFunctions.Get_Element(
                    data_set, wait
                )  # Get the element object or "zeuz_failed"

                if (type(Element) == str and Element not in failed_tag_list) or (time.time() >= end_time):
                    break

            if type(Element) == str and Element in failed_tag_list:
                CommonUtil.ExecLog(
                    sModuleInfo, "Conditional Actions could not find the element", 3
                )
                logic_decision = False
                log_msg += "Element is not found\n"
            else:
                logic_decision = True
                log_msg += "Element is found\n"

        except:  # Element doesn't exist, proceed with the step data following the fail/false path
            CommonUtil.ExecLog(
                sModuleInfo, "Conditional Actions could not find the element", 3
            )
            logic_decision = False
            log_msg += "Element is not found\n"


    elif module == "common" or module == "database":  # compare variable or list, and based on the result conditional actions will work
        try:
            CommonUtil.ExecLog(
                sModuleInfo,
                "The action has been deprecated and will be removed at a later period.\n" +
                "Try our other action 'if else'",
                2)
            result = common.Compare_Variables(
                data_set
            )  # Get the element object or "zeuz_failed"
            if result in failed_tag_list:
                result = common.Compare_Lists_or_Dicts(data_set)
                if result in failed_tag_list:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Conditional Actions Result is False, Variable doesn't match with given value",
                        1,
                    )
                    logic_decision = False
                else:
                    logic_decision = True
            else:
                logic_decision = True
        except:  # Element doesn't exist, proceed with the step data following the fail/false path
            CommonUtil.ExecLog(
                sModuleInfo, "Conditional Actions could not find the variable", 3
            )
            logic_decision = False

    elif module == "rest":
        CommonUtil.ExecLog(
            sModuleInfo,
            "The action has been deprecated and will be removed at a later period.\n" +
            "Try our other action 'if else'",
            2)
        Get_Element_Step_Data = getattr(eval(module), "Get_Element_Step_Data")
        element_step_data = Get_Element_Step_Data(
            [data_set]
        )  # Pass data set as a list, and get back anything that's not an "action" or "conditional action"
        Validate_Step_Data = getattr(eval(module), "Validate_Step_Data")
        returned_step_data_list = Validate_Step_Data(
            element_step_data[0]
        )  # Make sure the element step data we got back from above is good
        if (returned_step_data_list == []) or (returned_step_data_list == "zeuz_failed"):  # Element step data is bad, so fail
            CommonUtil.ExecLog(sModuleInfo, "Element data is bad: %s" % str(element_step_data), 3)
            return "zeuz_failed", []
        else:  # Element step data is good, so continue
            # Check if element from data set exists on device
            try:
                Get_Response = getattr(eval(module), "Get_Response")
                Element = Get_Response(element_step_data[0])
                if Element == "zeuz_failed":  # Element doesn't exist, proceed with the step data following the fail/false path
                    logic_decision = False
                else:  # Any other return means we found the element, proceed with the step data following the pass/true pass
                    logic_decision = True
            except Exception:  # Element doesn't exist, proceed with the step data following the fail/false path
                CommonUtil.ExecLog(sModuleInfo, "Could not find element in the by the criteria...", 3)
                logic_decision = False
                return CommonUtil.Exception_Handler(sys.exc_info()), []

    elif module == "utility":
        CommonUtil.ExecLog(
            sModuleInfo,
            "The action has been deprecated and will be removed at a later period.\n" +
            "Try our other action 'if else'",
            2)
        Get_Path_Step_Data = getattr(eval(module), "Get_Path_Step_Data")
        element_step_data = Get_Path_Step_Data(
            data_set
        )  # Pass data set as a list, and get back anything that's not an "action" or "conditional action"
        Validate_Path_Step_Data = getattr(eval(module), "Validate_Path_Step_Data")
        returned_step_data_list = Validate_Path_Step_Data(
            [element_step_data[0]]
        )  # Make sure the element step data we got back from above is good
        if (returned_step_data_list == []) or (
            returned_step_data_list == "zeuz_failed"
        ):  # Element step data is bad, so fail
            CommonUtil.ExecLog(
                sModuleInfo, "Element data is bad: %s" % str(element_step_data), 3
            )
            return "zeuz_failed", []
        else:  # Element step data is good, so continue
            # Check if element from data set exists on device
            try:
                find = getattr(eval(module), "find")
                Element = find(returned_step_data_list[0])
                if Element == False:
                    logic_decision = False
                else:
                    logic_decision = True
            except Exception:  # Element doesn't exist, proceed with the step data following the fail/false path
                CommonUtil.ExecLog(
                    sModuleInfo, "Could not find element in the by the criteria...", 3
                )
                logic_decision = False
                return CommonUtil.Exception_Handler(sys.exc_info()), []

    # *** Old method of conditional actions in the if statements above. Only kept for backwards compatibility *** #

    else:
        CommonUtil.ExecLog(
            sModuleInfo,
            "Either no module was specified in the Conditional Action line, or it is incorrect",
            3,
        )
        return "zeuz_failed", []

    # Process the path as defined above (pass/fail)

    inner_skip, outer_skip, next_level_step_data = [], [], []
    for left, mid, right in data_set:
        left = left.lower()
        mid = mid.lower()
        if "true" in left and "conditional action" in mid:
            outer_skip += get_data_set_nums(right)
            if logic_decision:
                for i in get_data_set_nums(right):
                    next_level_step_data.append(i)
                log_msg = if_else_log_for_actions(log_msg, next_level_step_data, "element")

        elif "false" in left and "conditional action" in mid:
            outer_skip += get_data_set_nums(right)
            if not logic_decision:
                for i in get_data_set_nums(right):
                    next_level_step_data.append(i)
                log_msg = if_else_log_for_actions(log_msg, next_level_step_data, "element")

    CommonUtil.ExecLog(sModuleInfo, log_msg, 1)

    while "f" in outer_skip: outer_skip.remove("f")
    while "p" in outer_skip: outer_skip.remove("p")
    if next_level_step_data == []:
        CommonUtil.ExecLog(
            sModuleInfo,
            "No actions found regarding. Skipping action %s" % [i+1 for i in outer_skip],
            2,
        )

    for data_set_index in next_level_step_data:
        if data_set_index in ("p", "f"):
            outer_skip = [i for i in range(len(step_data))]
            CommonUtil.ExecLog(sModuleInfo, "Step Exit called. Stopping Test Step.", 1)
            if data_set_index == "p":
                step_exit_fail_called = False   # Actually its already false. just adding for precaution
                step_exit_pass_called = True
                return "passed", outer_skip
            else:
                step_exit_fail_called = True
                step_exit_pass_called = False
                return "zeuz_failed", outer_skip
        elif data_set_index >= len(step_data):
            CommonUtil.ExecLog(
                sModuleInfo,
                "You did not define action %s. So skipping this action index" % str(data_set_index + 1),
                2
            )
            continue
        elif data_set_index == dataset_cnt:
            CommonUtil.ExecLog(
                sModuleInfo,
                "You are running an if else action within another if else action. It may create infinite recursion in some cases",
                2
            )
        if data_set_index not in inner_skip:
            result, skip = Run_Sequential_Actions(
                [data_set_index], executed_results=executed_results
            )  # Running
            inner_skip = list(set(inner_skip + skip))
            outer_skip = list(set(outer_skip + inner_skip))
            if result in failed_tag_list:
                return result, outer_skip

    CommonUtil.ExecLog(sModuleInfo, "Conditional action handled successfully", 1)

    return "passed", outer_skip


def bypass_bug(*args,):
    """ Suppose, there is a bug in the test product which is a pop-up that appears randomly and you need to close that pop-up
    So instead of putting that inside you testcase use this function.
    This function will read the action dataset from "Zeuz_Python_Node/bypass.json" file and run that action after every particular type action
    Example of bypass.json:
    [
      {
        "action_name": "Dialog",
        "action_disabled": "true",
        "step_actions": [
          ["web","optional parameter","click"],
          ["wait","optional option","2"],
          ["role","parent parameter","dialog"],
          ["class","element parameter","MuiButton-label"],
          ["text","element parameter","OK"],
          ["click","selenium optional action","click"]
        ]
      }
    ]
     """
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        if not bypass_exist:
            return
        bypass_path = Path(__file__).parent.parent.parent.parent / "bypass.json"
        curr_action = args[0].strip().lower()
        module = args[1].strip().lower()

        with open(bypass_path, "r") as file:
            all_actions = json.loads(file.read())

        for action in all_actions:
            disable = action["action_disabled"]
            if type(disable) == bool and disable:
                continue
            elif type(disable) == str and disable.strip().lower() == "true":
                continue
            action_name = action["action_name"]
            action_dataset = action["step_actions"]
            for left, mid, right in action_dataset:
                l = left.strip().lower()
                m = mid.strip().lower()
                r = right.strip().lower().split(",")
                if "selenium" in module and l in ("web", "selenium") and "optional" in m and curr_action in [i.strip() for i in r]:
                    break
                elif "appium" in module and l in ("mobile", "appium") and "optional" in m and curr_action in [i.strip() for i in r]:
                    break
                elif "windows" in module and l in ("desktop", "windows") and "optional" in m and curr_action in [i.strip() for i in r]:
                    break
                elif ("common" in module or "utility" in module) and l in ("common", "utility") and "optional" in m and curr_action in [i.strip() for i in r]:
                    break
                elif "rest" in module and l.replace(" ", "").replace("-", "").replace("_", "") in ("rest", "api", "restapi") and "optional" in m and curr_action in [i.strip() for i in r]:
                    break
            else:
                continue
            indices = []
            i = 0
            for left, mid, right in action_dataset:
                l = left.lower().replace(" ", "").replace("-", "").replace("_", "")
                m = mid.strip().lower()
                if l in ("web", "selenium", "mobile", "appium", "desktop", "windows", "common", "utility", "rest", "api", "restapi") and "optional" in m:
                    indices.append(i)
                i += 1
            indices = reversed(indices)
            for i in indices:
                del action_dataset[i]
            dataset = []
            action_row = None
            for i in action_dataset:
                dataset.append(tuple(i))
                if "action" in i[1].lower():
                    action_row = tuple(i)
            if action_row is None:
                continue
            CommonUtil.ExecLog("", "\n********** Starting Bypass action: %s **********\n%s" % (action_name, json.dumps(action, indent=2)), 4)
            if Action_Handler(dataset, action_row, False) == "zeuz_failed":
                CommonUtil.ExecLog(sModuleInfo, "Bypass action failed, however continuing", 2)
    except:
        return CommonUtil.Exception_Handler(sys.exc_info(), None, "Bypass action failed, however continuing")


def compare_variable_names(set, dataset):
    if set:
        for left, mid, right in dataset:
            m = mid.strip().lower()
            if m in ("compare", "element parameter"):
                l = left.strip()
                r = right.strip()
                if l.startswith("%|") and l.endswith("|%"):
                    CommonUtil.compare_action_varnames["left"] = l[2:-2]
                if r.startswith("%|") and r.endswith("|%"):
                    CommonUtil.compare_action_varnames["right"] = r[2:-2]
                return
    else:
        CommonUtil.compare_action_varnames = {"left": "Left", "right": "Right"}


@vtimed_func("SA.Action_Handler")
def Action_Handler(_data_set, action_row, _bypass_bug=True):
    """ Finds the appropriate function for the requested action in the step data and executes it """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function Start", 0)

    # Split data set row into the usable parts
    action_name = action_row[0]
    action_subfield = action_row[1]

    if str(action_name).startswith("%|"):  # if shared variable
        action_name = sr.get_previous_response_variables_in_strings(action_name)

    if str(action_subfield).startswith("%|"):  # if shared variable
        action_subfield = sr.get_previous_response_variables_in_strings(action_subfield)

    action_subfield = _route_playwright_action(action_name, action_subfield, _data_set)

    if action_subfield.lower().startswith("windows"):
        python_folder = []
        for location in subprocess.getoutput("where python").split("\n"):
            if "Microsoft" not in location:
                python_folder.append(location)
        try:
            python_location = "" if len(python_folder) == 0 else "by going to {}".format(python_folder[0].split("Python")[0] + "Python")
        except:
            python_location = ""

        full_python_version = sys.version.split(" ")[0]
        python_sub_version = re.search(r'\b\d+\.(\d+)\.\d+\b', full_python_version)

        if not 7 <= int(python_sub_version.group(1)) <= 11:
            error_msg = "You have the wrong Python version or bit"\
                +"\nThe Python version should be 3.7 <= x <= 3.11"\
                +"\nFollow this procedure"\
                +"\n1.Go to settings, then go to Apps and in search box type python and uninstall all python related things"\
                +"\n2.Delete your Python folder"\
                + python_location \
                +"\n3.Go to this link and download python https://www.python.org/ftp/python/3.11.4/python-3.11.4-amd64.exe"\
                +"\n4.During installation, give uncheck 'for all user' and check 'Add Python to Path'. This is very important."\
                +"\n5.Relaunch zeuz node_cli.py"
            CommonUtil.ExecLog(sModuleInfo, error_msg, 3)
            return "zeuz_failed" 

    module, function, original_module, screenshot = common.get_module_and_function(action_name, action_subfield)  # New, get the module to execute
    CommonUtil.prettify_limit = sr.Get_Shared_Variables("zeuz_prettify_limit")

    if module in failed_tag_list or module == "" or function == "":  # New, make sure we have a function
        CommonUtil.ExecLog(sModuleInfo, "You probably didn't add the module as part of the action. Eg: appium action", 3)
        return "zeuz_failed"

    # If this is a common function, try to get the webdriver for it, if there is one, and save it to shared variables. This will allow common functions to work with whichever webdriver they need
    if original_module != "":  # This was identified as a common module
        try:
            result = load_sa_modules(original_module)  # Load the appropriate module (in case its never been run before this common action has started)
            if result == "zeuz_failed":
                CommonUtil.ExecLog(sModuleInfo, "Can't find module for %s" % original_module, 3)
                return "zeuz_failed"

            common_driver = eval(original_module).get_driver()  # Get webdriver object
            sr.Set_Shared_Variables("common_driver", common_driver)  # Save in shared variable
        except:
            pass  # Not all modules have get_driver, so don't worry if this crashes

    # Strip the "optional" keyword, and module, so functions work properly (result of optional action is handled by sequential_actions)
    pre_sleep, post_sleep = 0,0
    data_set = []
    for row in _data_set:
        new_row = list(row)
        if row == action_row:
            new_row[1] = action_subfield
        if row[1].strip().lower() in ("optional parameter", "optional option"):
            if row[0].strip().lower() in ("screen capture", "screenshot", "ss"):
                screenshot = row[2].strip().lower()
                if screenshot in ("false", "no", "none", "disable"):
                    screenshot = "none"
                continue
            elif row[0].replace(" ", "").lower() in ("prettifylimit"):
                CommonUtil.prettify_limit = CommonUtil.parse_value_into_object(row[2].split(" ")[-1])
                continue
            elif row[0].replace(" ", "").lower() in ("prettifylimit"):
                CommonUtil.prettify_limit = CommonUtil.parse_value_into_object(row[2].split(" ")[-1])
                continue
            elif row[0].replace(" ", "").lower() in ("presleep"):
                pre_sleep = float(row[2].strip())
                continue
            elif row[0].replace(" ", "").lower() in ("postsleep"):
                post_sleep = float(row[2].strip())
                continue

        new_row[1] = new_row[1].replace("optional action", "action").replace("bypass","").replace("optional option","optional parameter").strip()
        if module in new_row[1]:
            new_row[1] = new_row[1].replace(module, "").strip()
        if original_module != "" and original_module in new_row[1]:
            new_row[1] = new_row[1].replace(original_module, "").strip()
        data_set.append(tuple(new_row))

    take_screenshot_settings = ConfigModule.get_config_value("RunDefinition", "take_screenshot")  # True/False to take screenshot from settings.conf

    if take_screenshot_settings.lower() == "false":
        screenshot = "none"

    sr.Set_Shared_Variables("screen_capture", screenshot.lower().strip())
    CommonUtil.set_screenshot_vars(sr.Shared_Variable_Export())
    # Common actions can capture a Playwright page, which belongs to the browser worker.
    capture_type, capture_driver = CommonUtil.current_screenshot()
    use_playwright_worker = module == "playwright" or original_module == "playwright" or (
        capture_type == "web"
        and type(capture_driver).__module__.startswith("playwright.")
    )

    # Convert shared variables to their string equivalent
    # if action_name not in skip_conversion_of_shared_variable_for_actions:
    compare_variable_names(True, data_set)
    with vtimed(f"SA.shared_variable_to_value [{action_name}]"):
        data_set = common.shared_variable_to_value(data_set)
    if data_set in failed_tag_list:
        return "zeuz_failed"

    # Execute the action's function
    try:
        result = load_sa_modules(module)  # Load the appropriate module
        if result == "zeuz_failed":
            CommonUtil.ExecLog(sModuleInfo, "Can't find module for %s" % module, 3)
            return "zeuz_failed"
        run_function = getattr(eval(module), function)  # create a reference to the function
        # Capture the BEFORE-action screen (debug/chatbot only) so the validator can
        # compare it against the AFTER capture taken once the action completes.
        if not use_playwright_worker:
            with vtimed(f"SA.TakeScreenShot.pre [{function}]"):
                CommonUtil.TakeScreenShot(function, pre_action=True)
        start_time = time.perf_counter()
        if pre_sleep:
            time.sleep(pre_sleep)
        elif module in CommonUtil.global_sleep and "_all_" in CommonUtil.global_sleep[module]:
            time.sleep(CommonUtil.global_sleep[module]["_all_"]["pre"])
        action = run_function
        if use_playwright_worker or module == "selenium":
            def run_browser_action(rows):
                if use_playwright_worker:
                    CommonUtil.TakeScreenShot(function, pre_action=True)
                try:
                    value = run_function(rows)
                    if use_playwright_worker:
                        CommonUtil.TakeScreenShot(function)
                    return value
                finally:
                    # Long loops may go minutes without a step boundary.
                    write_browser_logs(step_end=False)
            run_browser_action._zeuz_thread_affine = use_playwright_worker
            action = run_browser_action
        with vtimed(f"SA.run_action [{module}.{function}]"):
            result = _run_action_with_timeout(action, data_set)
        if module == "selenium":
            _record_selenium_browser(action_name, data_set, result)
        if post_sleep:
            time.sleep(post_sleep)
        elif module in CommonUtil.global_sleep and "_all_" in CommonUtil.global_sleep[module]:
            time.sleep(CommonUtil.global_sleep[module]["_all_"]["post"])
        action_duration = round(time.perf_counter() - start_time, 5)
        vlog(f"SA.action_perf [{action_name}] runtime={action_duration}s")
        CommonUtil.action_perf.append({
            "step_sequence": CommonUtil.current_step_sequence,
            "step_id": CommonUtil.current_step_id ,
            "label": CommonUtil.current_action_name,
            "module": action_subfield.split(" ")[0],
            "name": action_name,
            "runtime": action_duration,
            "page_reload": CommonUtil.action_perf[-1]["runtime"] if len(CommonUtil.action_perf) > 0 and action_name == "get performance metrics" else None,    # only valid for get_performance_metrics
            "time_stamp": CommonUtil.get_timestamp(),

        })
        compare_variable_names(False, [])
        if performance_action.zeuz_cycle != -1:
            CommonUtil.action_perf[-1]['cycle'] = performance_action.zeuz_cycle
        if not use_playwright_worker:
            with vtimed(f"SA.TakeScreenShot.post [{function}]"):
                CommonUtil.TakeScreenShot(function)
        CommonUtil.previous_action_name = CommonUtil.current_action_name
        if _bypass_bug:
            CommonUtil.print_execlog = False
            bypass_bug(action_name, action_subfield)
            CommonUtil.print_execlog = True
        return result  # Return result to sequential_actions()

    except Exception:
        CommonUtil.print_execlog = True
        return CommonUtil.Exception_Handler(sys.exc_info())


def _row_driver_id(data_set, default="default"):
    for left, _middle, right in data_set:
        if left.replace(" ", "").replace("_", "").replace("-", "").lower() in ("driverid", "drivertag"):
            return right.strip() or default
    return default


def _browser_owners():
    owners = sr.Get_Shared_Variables("zeuz_browser_backends", log=False)
    return owners if isinstance(owners, dict) else {}


def _route_playwright_action(action_name, action_subfield, data_set):
    """Keep old Selenium routing unless Playwright was explicitly selected."""
    words = action_subfield.lower().split()
    if not {"selenium", "playwright"}.intersection(words):
        return action_subfield
    override = next((right.strip().lower() for left, middle, right in data_set
                     if left.strip().lower() == "browser driver" and "optional" in middle.lower()), None)
    if override in ("selenium", "playwright") and action_name not in ("open electron app", "accessibility test"):
        return re.sub("selenium|playwright", override, action_subfield, flags=re.IGNORECASE)
    if action_name == "open electron app" and "playwright" in words:
        return re.sub("playwright", "selenium", action_subfield, flags=re.IGNORECASE)
    if action_name == "accessibility test" and "playwright" in words:
        return re.sub("playwright", "selenium", action_subfield, flags=re.IGNORECASE)
    owners = _browser_owners()
    selected = _row_driver_id(data_set, default="")
    if selected in owners and action_name in ("switch browser", "tear down browser", "teardown"):
        return re.sub("selenium|playwright", owners[selected], action_subfield, flags=re.IGNORECASE)
    if "playwright" in words or "selenium" not in words:
        return action_subfield
    try:
        requested = str(sr.Get_Shared_Variables("zeuz_browser_driver", log=False)).strip().lower()
    except Exception:
        requested = ""
    if requested != "playwright" or action_name == "accessibility test":
        return action_subfield
    if action_name == "open electron app":
        return action_subfield

    owners = _browser_owners()
    active = sr.Get_Shared_Variables("zeuz_active_browser_backend", log=False)
    if action_name == "switch browser":
        active = owners.get(_row_driver_id(data_set), "playwright")
    if active == "selenium":
        return action_subfield
    return re.sub("selenium", "playwright", action_subfield, flags=re.IGNORECASE)


def _record_selenium_browser(action_name, data_set, result):
    if result in failed_tag_list or action_name not in (
        "open browser", "go to link", "open electron app", "switch browser", "tear down browser", "teardown"
    ):
        return
    owners = _browser_owners()
    driver_id = _row_driver_id(data_set)
    if action_name in ("open browser", "go to link", "open electron app", "switch browser"):
        driver_id = selenium._session().current_driver_id or driver_id
        owners[driver_id] = "selenium"
        sr.Set_Shared_Variables("zeuz_active_browser_backend", "selenium")
    elif action_name in ("tear down browser", "teardown"):
        if _row_driver_id(data_set, default=""):
            owners.pop(driver_id, None)
        else:
            owners = {key: value for key, value in owners.items() if value != "selenium"}
        if selenium._session().selenium_details:
            selenium._publish_active_browser()
        else:
            sr.Set_Shared_Variables("zeuz_active_browser_backend", "playwright")
    sr.Set_Shared_Variables("zeuz_browser_backends", owners)
    CommonUtil.set_screenshot_vars(sr.Shared_Variable_Export())


'''if 49 pass
if 4-9 pass
if 4,9 pass
if 1,4-9 pass
if  4  ,9 ,10 pass
if  4  ,9 ,10, 120-20 passes
if any passes
if any any passes
if ay passes
this-1199athis+-1,this+1
'''
