# Playwright action compatibility

Set the runtime shared variable `zeuz_browser_driver` to `playwright` to run existing `selenium action` rows with Playwright, or use `playwright action` directly. Without that value, Selenium routing is unchanged. `open electron app` and `accessibility test` remain Selenium-owned.

## Browser ownership and cleanup

- `tear down browser` and `teardown` with no driver ID close all Selenium and Playwright sessions on the current browser worker. Use the optional `browser driver` row with `selenium` or `playwright` to limit cleanup to one backend.
- For a named `driver id` or `driver tag`, switch and teardown check the live sessions even after shared variables are cleared. A missing ID fails. If both backends use the same ID, specify `browser driver` to select one.
- Closing a background session preserves the active browser. Closing the last session of one backend restores the other backend when available.
- Cleanup attempts every selected session and reports failures. Repeating an unscoped teardown with no browsers open succeeds.

## Supported actions

The Playwright declaration set contains exactly these 55 Selenium-compatible actions:

`click`, `click and download`, `right click`, `double click`, `hover`, `keystroke keys`, `keystroke chars`, `text`, `validate full text`, `validate partial text`, `deselect all`, `select by visible text`, `deselect by visible text`, `select by value`, `deselect by value`, `select by index`, `deselect by index`, `open browser`, `open electron app`, `go to link`, `go to link v2`, `tear down browser`, `switch browser`, `get current url`, `navigate`, `handle alert`, `teardown`, `open new tab`, `close tab`, `upload file`, `drag and drop`, `get element info`, `scroll`, `scroll to element`, `scroll element to top`, `scroll to top`, `switch window`, `switch window or frame`, `switch window/tab`, `switch iframe`, `save attribute`, `save attribute values in list`, `extract table data`, `save web elements in list`, `take screenshot web`, `execute javascript`, `check uncheck all`, `check uncheck`, `multiple check uncheck`, `slider bar`, `resize window`, `change attribute value`, `capture network log`, `if element exists`, and `copy image into browser`.

Action values and supplemental rows retain their Selenium meanings. Common examples are `driver id`, `resolution`, `wait for element`, `wait time to page load`, `offset`, `use js`, `ignore case`, `variable`, `fullscreen`, `tab title`, `tab index`, `row`, `column`, `pixels`, `wait for download`, and `folder path`. Files, downloads, screenshots, saved elements, extracted values, URLs, dialog text, and network logs use the existing shared-variable contracts.

A normal `click` that times out because a visible, enabled target is outside the viewport requests centered scrolling inside the target's frame, then explicitly scrolls the main page using the target's page-relative bounds and retries the normal click once. Like Selenium, persistent pointer interception falls back to a JavaScript click. Both recoveries log a warning and exclude offset clicks and unrelated timeout causes; an element that remains outside the viewport still fails.

An explicit `use js` click dispatches `mousedown`, `mouseup`, and `click`, matching
the Selenium action. Normal text entry uses select-all/delete to clear, types the
requested text, and attempts a final click on the same element, as Selenium does.
If the input is replaced during the initial click, the action resolves a fresh
handle and retries once before clearing or typing. Connected inputs keep their
original handle when focus changes attributes used by the locator.
Without an action-level typing `delay`, native key-down/key-up events are queued
together, like ChromeDriver's `send_keys`, instead of awaiting each event before
sending the next. Keyboard handlers, including cancellation, still run normally;
non-US-layout characters retain Playwright's native text insertion behavior.
`keystroke chars` uses the same event delivery, including when no element is given.
An explicit nonzero text-action `delay` waits after each complete character, matching
Selenium's per-character `send_keys` loop. No deployment
delay variables or screenshots are required by this implementation.
Batching uses Playwright's internal sync/async bridge; run the compatibility tests
when upgrading Playwright.

`click and download` saves to the run's configured `initial_download_folder` before
moving the file to an optional destination. An existing same-named file in a
destination directory fails the action and preserves both files, matching Selenium.
Repeated downloads in the initial folder receive numbered filenames.

Delayed `drag and drop` keeps the original destination element through list
reordering and releases on that element after the requested pause, matching Selenium.

## Locator grammar

Locators accept exact attributes and text (`id`, `name`, `text`), partial matches (`*id`, `*text`), case-insensitive partial matches (`**id`, `**text`), `tag`, raw `css`/`css selector`, raw `xpath`, and positive or negative `index` rows. The relationship subfields are `parent parameter`, `child parameter`, `sibling parameter`, `preceding parameter`, and `following parameter`, including their numbered forms.

`wait`, `allow hidden`, `allow disable`, and `text filter` are optional rows. `save parameter` stores a locator; `get parameter` retrieves one. Locator roots may be saved elements, frames, nested elements, and open shadow roots using numbered `sr ... parameter` rows. Closed shadow roots are not accessible.

## Targeted diagnostics

Set the runtime shared variable `zeuz_playwright_diagnostics` to `true` for all
test cases, or a comma-separated list such as `TEST-0390,TEST-0391,TEST-0392`.
It is disabled by default. Use the same deployment mechanism as
`zeuz_browser_driver`.

The console and action logs receive JSON records prefixed with `PW_DIAGNOSTIC`
around clicks, double-clicks, text entry, attribute readbacks, and screenshots. Records include
case/step/action IDs, target attributes and bounds (`main_rect` uses main-page viewport coordinates), elements at the target's
center in its frame and the main page, active/hovered elements, visible overlays,
and the latest 30 pointer, focus, input, and change events per frame. Input values
and key characters are omitted; non-password input lengths are recorded.
Click events include their click count (`detail`). Selection attributes and up to
30 checkbox, switch, or busy controls per frame help diagnose selection changes.

These records supplement the existing error tracebacks; they do not create
Playwright `trace.zip` files. Send the complete console log after the rerun.
Collection errors do not change action results. Enabled diagnostics add browser
round trips and logging, so leave them disabled for timing comparisons.

## Browser launch mapping

| ZeuZ browser | Playwright engine |
|---|---|
| Chrome / ChromeHeadless | Chromium, `channel="chrome"` |
| Microsoft Edge Chromium / EdgeChromiumHeadless | Chromium, `channel="msedge"` |
| FireFox / FirefoxHeadless | Bundled Firefox |
| Safari | Bundled WebKit |

Launch rows support raw browser arguments, page-load strategy, resolution/viewport, proxy, locale, user agent, permissions, HTTPS error handling, Firefox preferences, download behavior, and Chromium `debugger address` CDP attachment. Opera fails explicitly.

The viewport uses runtime `window_size_x` and `window_size_y` when both are set, otherwise it defaults to 1920×1080 to match Selenium's maximized/headless node behavior. An explicit `resolution` row takes precedence.

Existing `capabilities` / `shared capability` and `add_experimental_option` /
`chromium option` rows accept their Selenium dictionaries. Legacy
`add experimental option` / `optional option` rows also work. Supported settings are

| Selenium setting | Playwright-mode behavior |
|---|---|
| `acceptInsecureCerts` | Sets the context's HTTPS error handling |
| `pageLoadStrategy` | Maps `normal`, `eager`, and `none` to navigation wait states |
| `goog:loggingPrefs`, `ms:loggingPrefs` | Configures the existing Chrome/Edge Selenium bridge, preserving raw `get_log(...)` callers |
| `prefs.profile.default_content_setting_values.notifications` | Applies Chromium's context-scoped notification permission. `0` restores prompts, `1` grants, and `2` denies |
| `prefs.profile.default_content_setting_values.popups` | Uses Chromium's popup blocker. `0` uses the browser default, `1` allows popups, and `2` enables blocking |

Shared capabilities take precedence over equivalent launch-option rows, matching
Selenium. Repeated capability or experimental-option dictionaries use the last row.
Popup preferences require a newly launched browser. Notification
preferences persist when tabs are replaced and preserve unrelated permissions.
Explicit browser arguments retain Chromium's usual precedence over preferences.
Launch settings are applied when a driver ID is created, so tear down a reused
browser before changing them.

Unknown capability, experimental-option, and preference keys are logged
individually and ignored. This includes the pictured
`profile.default_content_setting_values.redirects` preference. Ordinary browser
redirects continue normally. Chromium preferences and WebDriver logging preferences
are reported as unsupported on Firefox/WebKit. Raw WebDriver logging requires a
working Selenium compatibility bridge.

ZeuZ drains the bridge's browser console queue and any enabled performance queue
at step boundaries, including failed steps. During long loops it also checks the
active bridge after actions, at most once every two seconds. This works with
`zeuz_auto_teardown=False` and keeps the same browser and login. Set
`zeuz_collect_browser_log=False` to suppress console output in the test report.

Each bridge keeps unread entries in private, compressed temporary files. Raw
`get_log("browser")` and `get_log("performance")` calls return the saved and live
entries in order, then release the corresponding file. The Playwright
`capture network log` action clears the performance queue at start and stop as
before. Closing the bridge releases all remaining files. Allow temporary disk
space for unread logs. Read large queues regularly if you use raw WebDriver
logging, since each call returns a list of entries in memory.

Extension sideloading on branded Chrome/Edge is logged and ignored. The installer
exposes bundled Firefox and WebKit. Branded Chrome and Edge continue through their
existing installers.

## Execute Python compatibility

Playwright-launched Chrome and Edge expose a Selenium CDP bridge as the existing `selenium_driver` shared/global variable. Existing `execute python code` rows such as `selenium_driver.execute_script(...)` therefore control the same browser without test-data changes. The bridge is selected with its Playwright driver ID and detached during Playwright teardown; it does not own or close the browser.

This bridge is unavailable for Firefox and WebKit because Selenium's debugger attachment is Chromium-only. Commands that ChromeDriver itself does not support for debugger-attached sessions remain unsupported.

## Browser lifetime and memory checks

For automated runs, `zeuz_auto_teardown=on` closes browsers after each test.
`False`, `off`, `on_run_end` and `on_run_start_and_end` allow reuse across
test cases and deliveries of the same RunID. All modes close the browsers
before the final report. Interactive debug sessions retain their existing
cleanup controls.

When the server omits the selected test cases or sends an empty list, the
node keeps the RunID in progress until a final selection, DONE, CANCEL or a
different RunID arrives. A local run can finish without this metadata.

Each concurrent performance journey owns its browser sessions. Driver IDs
can repeat in different journeys. An action deadline can interrupt only the
local browser identified by that action. An application-level `TimeoutError`
fails the action without interrupting retained browsers. If a timed-out worker
is still running at the run boundary, the node withholds completion.

The node closes Selenium sessions and Playwright's Selenium bridges, contexts,
browsers and runtime. It checks its own browser, driver and Xvfb process trees
and terminates survivors. A browser attached through an external CDP endpoint
stays under its original owner's control. If cleanup fails, the node logs
`Browser cleanup failed` and withholds the normal completion report. The
existing watchdog can report the interrupted test as blocked.

### Crash recovery on Linux and macOS

The Node CLI starts one separate Python watcher when it registers its first
local browser process, including a driver, Playwright transport or Xvfb.
The watcher stays idle between runs. The Node stores PID and creation time
for the owner and tracked processes in a private directory under
`~/.zeuz/browser-recovery/`. Keep this directory writable by the Node user.
Each installation has its own scope and each running Node has its own file.

A normal watchdog restart blocks new launches and allows up to 15 seconds
for in-flight launches to register and cleanup to finish. If verification fails, the Node exits with status 1.
Use a service supervisor to relaunch it in that case. The Linux native
freeze timer also exits immediately after dumping stacks. On owner death
the separate watcher checks ownership, allows a short grace period, sends
SIGTERM, and escalates to SIGKILL for surviving processes. The next startup
retries abandoned records, including when the watcher died with the Node.
Each interpreter gets a fresh random identifier, even when a restart preserves
the PID. Local ChromeDriver and Playwright browser launches pass it to their
children through `ZEUZ_BROWSER_OWNER`. The watcher records descendants
independently. During recovery and final verification, the Node also checks
same-user browser processes for the exact identifier. A browser that loses its
identifier before observation, or blocks process inspection, may still require
operator investigation. The Node never tags a remote CDP browser.

Ordinary stall dumps include a `resources` line. For an abandoned browser
record, inspect `AutomationLog/watchdog/recovery_pid*.json` for the latest
available two-second sample, recovery-time sample and surviving PIDs. Samples
include available memory, host load averages, per-PID RSS in bytes and
Linux memory pressure when available. An empty survivor list means every
identified process exited or became a zombie. These files omit command
lines, URLs and environment variables.

Run `python -m pytest -q tests/test_browser_recovery.py` with the local
Chrome pair described below. Linux tests also use Xvfb when installed and
shorten the native timer to one second in a disposable subprocess.

### Reuse and logging

In parallel journeys, Python actions keep their own globals for saved functions,
classes and browser objects. Plain data assignments remain shared. A Selenium
session whose quit failed can be targeted for another teardown, but cannot be
switched to or reused. Retry teardown before opening that ID again.

The Node preserves `zeuz_collect_browser_log=False` across cases in one RunID.
WebDriver diagnostic reads wait at most two seconds per poll, with a shorter
budget near an action deadline. A stalled poll emits a warning. Its late records
remain available to the raw log reader while the session is open.

### Run diagnostics

To diagnose memory pressure, set `zeuz_browser_memory=true` for a diagnostic
run. Look for `BROWSER_MEMORY` JSON records in the node log. Sampling is off
by default. Each record includes the RunID, case, phase and one row per
process, including the node's Python process.

- `test_end` samples memory before automatic teardown. Check for steadily
  growing renderer counts, repeated browser launches, or growth in one PID
  across similar tests. Record the peak while runs overlap as well.
- `run_end` samples after verified cleanup. Only the Python node should
  remain in that sample. Compare it with the next run's baseline.
- On Linux, sum `pss_mib` across distinct PIDs when available. Proportional
  set size divides shared pages among processes. Summing `rss_mib` counts
  shared pages repeatedly. A process viewer can also show the same process's
  memory on multiple thread rows. Virtual address space does not measure RAM.

For parallel deployments, increase concurrency gradually while monitoring
host `MemAvailable` and checking kernel OOM logs. Closing completed sessions
cannot reduce the working set of browsers that are still running. If the
active workload alone exhausts RAM, reduce concurrent runs or spread them
across hosts. Close unused tabs and use per-test teardown where login reuse
is unnecessary.

To run the offline lifecycle tests, set `CHROME_BIN` to a local Chrome for
Testing executable and put the matching `chromedriver` on `PATH`. Run
`python -m pytest -q tests/test_browser_cleanup.py` with permission to inspect
child processes. The real-browser cases use local pages and synthetic cookies.

## Network capture: Firefox/WebKit memory retention and OOM

**Known limitation:** long-running Firefox or WebKit (Safari) sessions that use
`capture network log` can retain network objects between tests, particularly with
`zeuz_auto_teardown=False` and `include response body=true`. The Chromium capture
fix does not eliminate this risk in Firefox/WebKit.

### Symptoms and cause

Watch for Python/Playwright-driver memory growing across tests, eventual
out-of-memory (OOM) kills, or a run abruptly stopping without a Python traceback.
On Linux, an OOM-related systemd scope shutdown can also remove the tmux pane or
session even though the VM never rebooted. These symptoms alone do not prove
network retention; inspect kernel logs for `Out of memory`, `Killed process`, and
the system journal for `oom-kill`. The process chosen for the kill is not
necessarily the only large memory consumer.

Playwright's event-based network API creates live `Request`/`Response` objects
that can remain referenced inside its connection/dispatcher registries. Reading
response bodies can additionally cache data in the Playwright driver. Clearing
ZeuZ's `state["network"]`, deleting the saved output variable, or calling Python
`gc.collect()` does not release objects still referenced by Playwright. Removing
listeners stops future reporting but does not dispose of previously reported
objects. Reloading the page is not equivalent to closing it.

The original retention was reproduced on Chromium with Playwright **1.62.0**;
the Firefox/WebKit fallback retains the same kind of event-based capture. A
Firefox/WebKit OOM was **not separately reproduced** during that investigation.
Recheck retention behavior when changing Playwright versions. See Playwright's
[request-history lifetime documentation](https://playwright.dev/python/docs/api/class-page#page-requests).

### Current implementation and safe mitigations

- **Chrome/Edge/Chromium:** capture uses a temporary CDP session through
  Playwright's `context.new_cdp_session()`. It collects plain network details and
  retrieves bodies without creating Playwright request/response history. Stop
  disables tracking and detaches the session. This does not use Selenium to
  capture traffic and does not close the browser or clear login state.
- **Firefox/WebKit:** CDP is unavailable. Capture therefore uses native
  Playwright response events, subscribed only between start and stop. Test-end
  cleanup also removes unfinished captures, including after failures, regardless
  of `zeuz_auto_teardown`. This limits capture lifetime, but does not guarantee
  release of the internal request/response history.
- If session reuse is unnecessary, use `zeuz_auto_teardown=on`. Otherwise, close
  and recreate the page/context or explicitly tear down the browser at suitable
  test boundaries, accounting for lost page state and any required login.
  Avoid capturing traffic or response bodies that the tests do not need.
- More RAM/swap provides headroom, not a retention fix. Do not substitute
  `page.requests()` for complete capture without changing the action contract:
  its bounded recent-request history can omit earlier requests from a test.

### Where to investigate

In [Playwright/BuiltInFunctions.py](../Framework/Built_In_Automation/Web/Playwright/BuiltInFunctions.py),
start with `_capture_network_page` (Firefox/WebKit fallback),
`_capture_network_target` (Chromium CDP), `capture_network_log`, and
`_stop_network_capture`. `cleanup_network_captures` is called on the action worker
from the `run_test_case` finalizer in [MainDriverApi.py](../Framework/MainDriverApi.py).

The regression test
`test_cdp_capture_reuses_browser_without_retaining_network_objects` in
[test_playwright_compat.py](../tests/test_playwright_compat.py) checks repeated
Chromium captures, iframe traffic, retained object counts, and preserved session
state. It is not a Firefox/WebKit memory regression test. For those engines,
compare repeated captures on one long-lived page with page/context teardown;
check object retention as well as RSS, since freeing objects need not immediately
return allocated memory to the OS.
