# -*- coding: utf-8 -*-
# -*- coding: cp1252 -*-

# shared_variables
import copy
import os
import json
import inspect, sys, time, collections
import string
import random
import threading
from collections.abc import Mapping, MutableMapping, MutableSequence
from contextlib import contextmanager
from itertools import islice
import re
from Framework.Utilities import CommonUtil, browser_processes
from Framework.Utilities.CommonUtil import passed_tag_list, failed_tag_list
from datetime import datetime
from dateutil.relativedelta import relativedelta
from Framework.Utilities.decorators import logger, deprecated
from .data_collector import DataCollector


global shared_variables
test_action_info = []
shared_variables = {}
protected_variables = []  # Used to ensure internally used shared variables can't be overwritten by step data
attachment_variables = {}

MODULE_NAME = inspect.getmodulename(__file__)
data_collector = DataCollector()


# Browser handles cannot be shared between concurrent user journeys. All
# other shared variables retain their existing node-wide semantics.
_BROWSER_KEYS = frozenset({
    "selenium_driver", "playwright_page", "common_driver", "zeuz_browser_backends",
    "zeuz_active_browser_backend", "screen_capture",
})
_browser_local = threading.local()
_CONTAINERS = (Mapping, MutableSequence, tuple, set, frozenset, collections.deque)


def _contains_browser_handle(value, seen=None):
    """Recognize native and Playwright objects without importing optional backends."""
    if isinstance(value, (str, bytes, int, float, bool, type(None))):
        return False
    if isinstance(value, _CONTAINERS):
        if seen is None:
            seen = set()
        if id(value) in seen:
            return False
        seen.add(id(value))
        if isinstance(value, Mapping):
            return any(_contains_browser_handle(k, seen) or _contains_browser_handle(v, seen)
                       for k, v in value.items())
        return any(_contains_browser_handle(item, seen) for item in value)
    return any(cls.__module__.startswith(("selenium.webdriver.", "playwright.", "appium.webdriver."))
               for cls in type(value).__mro__)


def _write_store(key, value, *, mutate=False):
    store = _variables_for(key)
    if store is shared_variables and browser_processes.parallel() and _contains_browser_handle(value):
        store = _browser_local.__dict__.setdefault("private", {})
        if mutate and key in shared_variables:
            # Never append a handle into a container still visible to peers.
            store[key] = copy.copy(shared_variables[key])
    return store


def _isolated_input(key, value, memo):
    if _contains_browser_handle(value):
        raise KeyError(key)
    if isinstance(value, _CONTAINERS):
        _pin_python_objects(value, memo, set())
        return copy.deepcopy(value, memo)
    return value


def _read_variable(key):
    store = _variables_for(key)
    value = store[key]
    if store is shared_variables and browser_processes.parallel():
        # Getters outside a Python action also need an isolated view.
        return _isolated_input(key, value, {})
    return value


def _variables_for(key):
    if browser_processes.parallel():
        if key not in _BROWSER_KEYS and hasattr(_browser_local, "active"):
            return _browser_local.active
        if key in getattr(_browser_local, "private", {}):
            return _browser_local.private
        if key not in _BROWSER_KEYS:
            if browser_processes.action_cancelled():
                return _browser_local.__dict__.setdefault("private", {})
            return shared_variables
        if not hasattr(_browser_local, "values"):
            _browser_local.values = {}
        return _browser_local.values
    return shared_variables

# Parts of a key name (lowercase, letters and digits only) that mark its value
# as a credential, e.g. "password", "API_KEY", "clientSecret", "auth-token".
_SENSITIVE_KEY_PARTS = (
    "password", "passwd", "passphrase", "pwd", "secret", "token",
    "apikey", "accesskey", "privatekey", "authorization", "credential",
)
_MASK = "*****"


def _is_sensitive_key(key):
    normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)


def mask_sensitive_values(value, key=None):
    """Return a copy of `value` for printing, with credential-like entries masked.

    An entry is masked when its key (or `key`, for the value itself) looks like
    a credential. Dicts and lists are masked recursively; `value` is not modified.
    """
    if key is not None and _is_sensitive_key(key):
        return _MASK
    if isinstance(value, dict):
        return {k: mask_sensitive_values(v, k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_sensitive_values(v) for v in value]
    return value


def Set_Shared_Variables(
    key,
    value,
    protected=False,
    attachment_var=False,
    print_variable=True,
    pretty=True,
    print_raw=False,
    mask_sensitive=False,
):
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables, protected_variables

        if key in ("", None):
            return "zeuz_failed"
        if attachment_var:
            global attachment_variables
            attachment_variables[key] = value
        else:
            if key.startswith("__") and key.endswith("__"):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "You cannot use '{k}' because it has double underscore both at beginning and end which are Special Variables in python".format(k=key),
                    3,
                )
                return "zeuz_failed"
            if not re.search("^[a-zA-Z_][a-zA-Z_0-9]*$", key):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    f"'{key}' is not a valid variable name. valid variable name rules-\n" +
                    "1. A variable name can only contain Letters a-z, underscore _ and Digits 0-9\n" +
                    "2. A variable name Cannot Start with Digits 0-9",
                    3,
                )
                return "zeuz_failed"
            if key in CommonUtil.common_modules:
                # Todo: Suggest a valid name according to what user is trying to define
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "You are trying to overwrite a zeuz internal variable '{m}'. Please Choose a slightly different name. Example: {mc}, {mu}, _{m}, {m}_".format(m=key, mu=key.upper(), mc=key.capitalize()),
                    2
                )
            if protected:
                protected_variables.append(key)  # Add to list of protected variables
                protected_variables = list(set(protected_variables))
            else:  # Check if user is trying to overwrite a protected variable
                if key in protected_variables:  # If we find a match, exit with failure
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Error: You tried to overwrite protected variable '%s'. Please choose a different variable name."
                        % key,
                        3,
                    )
                    return "zeuz_failed"

            # Good to proceed
            _write_store(key, value)[key] = value
            if key.startswith("zeuz_session_"):
                CommonUtil.global_var[key] = shared_variables["run_id"]
            if key in CommonUtil.zeuz_disable_var_print.keys():
                CommonUtil.zeuz_disable_var_print[key] = value

        if print_variable:
            # Only what is printed is masked; the stored value stays intact.
            printed_value = mask_sensitive_values(value, key) if mask_sensitive else value
            if print_raw:
                try:
                    CommonUtil.ExecLog(
                        sModuleInfo, "Raw variable data: %s" % printed_value, 4,
                    )
                except:
                    pass

            try: val = json.dumps(printed_value, indent=2)
            except: val = str(printed_value)

            CommonUtil.ExecLog(
                sModuleInfo, "Saved variable: %s" % key, 1,
                variable={
                    "key": key,
                    "val": val
                }
            )

            if pretty:
                # Try to get a pretty print.
                CommonUtil.prettify(key, val)

        return "passed"
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Set_List_Shared_Variables(list_name, key, value, protected=False):
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables, protected_variables
        if (
            key == ""
            or key == None
            or value == ""
            or value == None
            or list_name == ""
            or list_name == None
        ):  # if input is invalid
            return "zeuz_failed"
        else:  # Valid input
            if protected:
                protected_variables.append(key)  # Add to list of protected variables
            else:  # Check if user is trying to overwrite a protected variable
                if key in protected_variables:  # If we find a match, exit with failure
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Error: You tried to overwrite protected variable '%s'. Please choose a different variable name."
                        % key,
                        3,
                    )
                    return "zeuz_failed"

            store = _write_store(list_name, value, mutate=True)
            # Good to proceed
            if list_name in store:
                store[list_name][key] = value

                # Try to get a pretty print.
                CommonUtil.prettify(key, value)
                CommonUtil.ExecLog(
                    sModuleInfo, "Saved variable: %s" % key, 1,
                    variable={
                        "key": key,
                        "val": json.dumps(CommonUtil.parse_value_into_object(value), indent=2, sort_keys=True)
                    }
                )
                CommonUtil.ExecLog(
                    sModuleInfo, "Saved variable:\n%s = %s" % (key, value), 0
                )
                return "passed"
            else:  # create dict if now available
                store[list_name] = collections.OrderedDict()
                store[list_name][key] = value

                # Try to get a pretty print.
                CommonUtil.prettify(key, value)

                CommonUtil.ExecLog(
                    sModuleInfo, "Saved variable:\n%s = %s" % (key, value), 0
                )
                return "passed"
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Append_List_Shared_Variables(key, value, protected=False, value_as_list=False):
    """ Creates and appends a python list variable """

    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables, protected_variables

        # Verify input
        key = key.strip()
        if not value_as_list:
            value = value.strip()
        if key == "":  # value can be empty
            return "zeuz_failed"

        # Check if protected
        if protected:
            protected_variables.append(key)  # Add to list of protected variables
        else:  # Check if user is trying to overwrite a protected variable
            if key in protected_variables:  # If we find a match, exit with failure
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Error: You tried to overwrite protected variable '%s'. Please choose a different variable name."
                    % key,
                    3,
                )
                return "zeuz_failed"

        store = _write_store(key, value, mutate=True)
        # Create list if non-existent
        if not key in store:
            CommonUtil.ExecLog(sModuleInfo, "Creating new list", 0)
            store[key] = []

        if (
            key in store and store[key] == {}
        ):  # if initialized as a dict through "Initialize List" action, convert it to list
            store[key] = []

        # Append list
        store[key].append(value)
        CommonUtil.ExecLog(
            sModuleInfo,
            "Appending list %s with %s. Now is: %s"
            % (str(key), str(value), str(store[key])),
            0,
        )
        return "passed"

    except:
        CommonUtil.Exception_Handler(sys.exc_info())


@deprecated
def Append_Dict_Shared_Variables(key, value, protected=False, parent_dict=""):
    """ Creates and appends a python list variable """

    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables, protected_variables

        # Verify input
        key = key.strip()
        if key == "":
            return "zeuz_failed"

        # Check if protected
        if protected:
            protected_variables.append(key)  # Add to list of protected variables
        else:  # Check if user is trying to overwrite a protected variable
            if key in protected_variables:  # If we find a match, exit with failure
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Error: You tried to overwrite protected variable '%s'. Please choose a different variable name."
                    % key,
                    3,
                )
                return "zeuz_failed"

        store = _write_store(parent_dict or key, value, mutate=True)
        if parent_dict == "":
            # Create list if non-existent
            if not key in store:
                CommonUtil.ExecLog(sModuleInfo, "Creating new dict", 0)
                store[key] = collections.OrderedDict()
            for k in value:
                # Append list
                store[key][k] = value[k]
        else:
            # Create list if non-existent
            if not parent_dict in store:
                CommonUtil.ExecLog(sModuleInfo, "Creating new dict", 0)
                store[parent_dict] = collections.OrderedDict()
            store[parent_dict][key] = value

        return "passed"

    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Get_Shared_Variables(key, log=True):
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables
        if key in ("", None):  # if input is invalid
            return "zeuz_failed"
        if key in attachment_variables:
            return attachment_variables[key]
        try:
            return _read_variable(key)
        except KeyError:
            pass
        if log:
            CommonUtil.ExecLog(sModuleInfo, "No Such variable named '%s' found in shared variables" % key, 3)
        return "zeuz_failed"
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Get_List_from_Shared_Variables(list_name):
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables
        if list_name == "" or list_name == None:  # if input is invalid
            return "zeuz_failed"
        else:
            try:
                value = _read_variable(list_name)
            except KeyError:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "List named %s does not exist on shared variables" % list_name,
                    3,
                )
                return "zeuz_failed"
            CommonUtil.ExecLog(
                sModuleInfo, "Accessed variable:\n%s = %s" % (list_name, value), 0
            )
            return value
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Remove_From_Shared_Variables(key, attachment_var=False):
    """ Remove if a variable already exists and return the value or false """

    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables
        if key in ("", None):  # if input is invalid
            return "zeuz_failed"
        elif attachment_var:
            return attachment_variables.pop(key, "zeuz_failed")
        else:  # Valid input
            store = _variables_for(key)
            if store is shared_variables and browser_processes.parallel() and _contains_browser_handle(store.get(key)):
                return "zeuz_failed"
            return store.pop(key, "zeuz_failed")
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Test_Shared_Variables(key):
    """ Test if a variable already exists and return true or false """

    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables
        if key == "" or key == None:  # if input is invalid
            return "zeuz_failed"
        else:  # Valid input
            if key in _variables_for(key):  # Test if key/variable exists
                CommonUtil.ExecLog(sModuleInfo, "Variable %s exists" % key, 0)
                return True
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "No Such variable named '%s' found in shared variables" % key,
                    0,
                )
                return False
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Show_All_Shared_Variables():
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global shared_variables
        if len(shared_variables) > 0:
            CommonUtil.ExecLog(sModuleInfo, "##Shared Variable Fields with Value##", 1)
            for each in shared_variables:
                CommonUtil.ExecLog(
                    sModuleInfo, "%s : %s" % (each, shared_variables[each]), 1
                )
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def Handle_Step_Data_Variables(step_data):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        changed_step_data = []
        for dataset in step_data:
            changed_dataset = []
            for row in dataset:
                changed_row = []
                for each in row:
                    if each == True or each == False or each == "":
                        changed_row.append(each)
                    else:
                        if "|%" in each:
                            replaced_value = get_previous_response_variables_in_strings(
                                each
                            )
                            if replaced_value in failed_tag_list:
                                CommonUtil.ExecLog(
                                    sModuleInfo, "Step Data Format Not Appropriate", 3
                                )
                                return "zeuz_failed"
                            else:
                                changed_row.append(replaced_value)
                        else:
                            changed_row.append(each)
                changed_dataset.append(changed_row)
            changed_step_data.append(changed_dataset)
        return changed_step_data
    except:
        CommonUtil.Exception_Handler(sys.exc_info())


def handle_nested_rest_json(result, string):
    if str(string).startswith("rest_response"):
        string = string[13:]
        splitted = string.split("[")
        indexes = []
        for each in splitted:
            if each != "":
                if "]" in each:
                    index = each.split("]")[0]
                    index = index.strip()
                    try:
                        int(index)
                        indexes.append(int(index))
                    except ValueError:
                        indexes.append(str(index))
                else:
                    return "zeuz_failed"

        ans = result
        for each in indexes:
            try:
                ans = ans[each]
            except ValueError as e:
                return "zeuz_failed"
        return ans

    else:
        return "zeuz_failed"


class VariableParser:
    """Helper class for parsing the values of different indices as
          specified in [ ] square brackets of a variable.
    """

    @staticmethod
    def get_number(idx):
        try: return int(idx)
        except: return None
    

    @staticmethod
    def get_string(idx):
        if isinstance(idx, str):
            if idx[0] in ("'", '"'):
                return idx[1:len(idx)-1]

            return None
        return None

    
    @staticmethod
    def get_slice(idx):
        try:
            sp = idx.split(":")
            if len(sp) > 1:
                left, right = sp[0], sp[1]

                try: left = int(left)
                except: left = Get_Shared_Variables(left, log=False)

                try: right = int(right)
                except: right = Get_Shared_Variables(right, log=False)

                if "zeuz_failed" == left:
                    left = None
                else:
                    left = int(left)

                if "zeuz_failed" == right:
                    right = None
                else:
                    right = int(right)

                return left, right

        except: pass
        return None, None


    @staticmethod
    def get_variable(idx):
        val = Get_Shared_Variables(idx, log=False)
        return val if val != "zeuz_failed" else None


def generate_zeuz_code_if_not_json_obj(val):
    try:
        json.dumps(val)
        return val
    except:
        while True:
            code = "#ZeuZ_map_code#" + ''.join(random.choices(string.ascii_letters + string.digits + '!#$%&()*+,-./:;<=>?@[]^_`{|}~', k=15))
            if code not in CommonUtil.ZeuZ_map_code and code not in CommonUtil.browser_map_codes.__dict__:
                break
        if browser_processes.parallel() and _contains_browser_handle(val):
            CommonUtil.browser_map_codes.__dict__[code] = val
        else:
            CommonUtil.ZeuZ_map_code[code] = val
        return code 

def parse_variable(name):
    """Parses a given variable and returns its value.

    The variable can be indexed, similar to how Python's variables are
    indexed - lists and dictionaries with [ ] square brackets.

    If a tilde ~ character is specified in front of the variable name,
    then data collector is run, which collects data from a given
    pattern.

    Patterns:
    
        "_" (underscore) - match all list items.
        "*" (asterisk)   - match all values of dictionaries.
        "*xyz"           - partial match for dictionary keys ending with "xyz"
        "xyz*"           - partial match for dictionary keys starting with "xyz"

    Args:

        name: Variable name with indices specified if necessary.

    Examples:
        
        var
        var["hello"]
        var[hello] - Fetch hello from shared variables.
        var[3]
        var[2:5]
        var[left:right] - Fetch left and right from shared variables.
        var["hello"][3][2:5]

        var{_, *, occurrence, _, line}
        var{_, error*, occurrence, _, line}
        var{_, *error, occurrence, _, line}
        var{_, *, occurrence, _, message}
        var{0, error2, occurrence, 0, message}
        var{_, error1, type}{_, *, type} - Two patterns.
        var{pattern_1}{pattern_2}{pattern_3} - Three patterns.

        var(key1, key2) - Find 'key1' and 'key2' in the data and store their result.
        var(key1, key2)(key3, key4) - Two key patterns.


    Returns:

        Value of the variable at the given index (if specified).
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Pattern to match [] {} () brackets.
        class a:
            pass
        pattern = r"[\[\{\(](.*?)[\)\}\]]"
        indices = re.findall(pattern, name)

        # For printing log.
        copy_of_name = name

        if len(indices) > 0 and re.search("^[a-zA-Z_][a-zA-Z_0-9]*{", name) and Test_Shared_Variables(name[: name.find("{")]):
            # regex: startswith valid_var_name{
            # Data collector with pattern.
            # Match with the following pattern.
            # var_name{pattern1}{pattern2}{...}
            # Optional post-indexing: var_name{pattern}[0] to get single value

            name = name[: name.find("{")]
            val = Get_Shared_Variables(name, log=False)

            if val == "zeuz_failed":
                return "zeuz_failed"

            # Separate {} collector patterns from trailing [] post-indices
            rest = copy_of_name[copy_of_name.find("{"):]
            last_brace = rest.rfind("}")
            trailing = rest[last_brace + 1:] if last_brace >= 0 else ""
            collector_patterns = re.findall(r"\{(.*?)\}", rest)
            post_indices = re.findall(r"\[(.*?)\]", trailing)

            result = []

            for idx in collector_patterns:
                result.append(data_collector.collect(idx, val, "pattern"))

            if len(collector_patterns) > 1:
                result = list(zip(*result))
            elif len(collector_patterns) == 1:
                result = result[0]

            # Apply post-indexing if specified (e.g., var{pattern}[0] to get single value)
            for idx in post_indices:
                try:
                    result = result[int(idx)]
                except (ValueError, IndexError, TypeError) as e:
                    CommonUtil.ExecLog(sModuleInfo, "Post-index [%s] could not be applied to data collector result: %s" % (idx, str(e)), 3)
                    return "zeuz_failed"

             # send variable value in report logs and terminal
            if str(shared_variables['zeuz_enable_variable_logging']).lower() in {"on", "yes", "true", "1"}:
                CommonUtil.AddVariableToLog(sModuleInfo, copy_of_name, result)

            # Print to console.
            # CommonUtil.prettify(copy_of_name, result)
            return result
        elif len(indices) > 0 and re.search(r"^[a-zA-Z_][a-zA-Z_0-9]*\(", name) and Test_Shared_Variables(name[: name.find("(")]) and type(Get_Shared_Variables(name[: name.find("(")], log=False)) not in (type(lambda a:a), type(a)):
            # regex: startswith valid_var_name(
            # Data collector with keys.
            # Match with the following pattern.
            # var_name(pattern1)(pattern2)(...)
            # Optional post-indexing: var_name(key)[0] to get single value

            name = name[: name.find("(")]
            val = Get_Shared_Variables(name, log=False)

            if val == "zeuz_failed":
                return "zeuz_failed"

            # Separate () collector patterns from trailing [] post-indices
            rest = copy_of_name[copy_of_name.find("("):]
            last_paren = rest.rfind(")")
            trailing = rest[last_paren + 1:] if last_paren >= 0 else ""
            collector_patterns = re.findall(r"\((.*?)\)", rest)
            post_indices = re.findall(r"\[(.*?)\]", trailing)

            result = []

            for idx in collector_patterns:
                result.append(data_collector.collect(idx, val, "key"))

            if len(collector_patterns) == 1:
                result = result[0]

            # Apply post-indexing if specified (e.g., var(key)['line'][0] to get single value)
            for idx in post_indices:
                try:
                    result = result[int(idx)]
                except ValueError:
                    # Try string key access (e.g., var(key)['line'])
                    try:
                        result = result[idx.strip("'\"")]
                    except (KeyError, TypeError, IndexError) as e:
                        CommonUtil.ExecLog(sModuleInfo, "Post-index [%s] could not be applied to key collector result: %s" % (idx, str(e)), 3)
                        return "zeuz_failed"
                except (IndexError, TypeError) as e:
                    CommonUtil.ExecLog(sModuleInfo, "Post-index [%s] could not be applied to key collector result: %s" % (idx, str(e)), 3)
                    return "zeuz_failed"

            if str(shared_variables['zeuz_enable_variable_logging']).lower() in {"on", "yes", "true", "1"}:
                CommonUtil.AddVariableToLog(sModuleInfo, copy_of_name, result)

            # CommonUtil.prettify(copy_of_name, result)
            return result
        else:
            from .secrets import secret
            
            eval_context = Shared_Variable_Export()
            if eval_context is shared_variables:
                eval_context = eval_context.copy()
            eval_context['secret'] = secret
            
            val = eval(name, eval_context)
            if browser_processes.parallel() and _contains_browser_handle(val):
                # Sync browser objects cannot be deep-copied for variable logging.
                return generate_zeuz_code_if_not_json_obj(val)
            val_to_print = copy.deepcopy(val)

            for each_var in CommonUtil.zeuz_disable_var_print.keys():
                if each_var in name:
                    val_to_print = '*****'
                    break
            
            if 'secret[' in name:
                secret_key_match = re.search(r"secret\[['\"](.*?)['\"]\]", name)
                if secret_key_match:
                    secret_key = secret_key_match.group(1)
                    if secret_key not in CommonUtil.zeuz_disable_var_print:
                        CommonUtil.zeuz_disable_var_print[secret_key] = val
                    val_to_print = '*****'

            if str(shared_variables['zeuz_enable_variable_logging']).lower() in {"on", "yes", "true", "1"} and not "os.environ" in name:
                CommonUtil.AddVariableToLog(sModuleInfo, copy_of_name, val_to_print)

            # Print to console.
            # if not "os.environ" in name:
                # CommonUtil.prettify(copy_of_name, val_to_print)
            return generate_zeuz_code_if_not_json_obj(val)
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


def get_previous_response_variables_in_strings(step_data_string_input):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        input = str(step_data_string_input)
        output = ""
        while "%|" in input and "|%" in input:
            splitted = input.split("%|", 1)
            output += splitted[0]
            splitted = splitted[1].split("|%", 1)
            input = splitted[1]
            var_name = splitted[0]
            if var_name in attachment_variables:
                generated_value = attachment_variables[var_name]
                CommonUtil.prettify(var_name, generated_value)
            elif var_name.startswith("random_data"):
                full_string = var_name
                if "(" in full_string:
                    temp = full_string.split("(")
                    params = temp[1].split(")")[0]
                    if isinstance(CommonUtil.parse_value_into_object(params.strip()), list):
                        random_string = str(random.choice(CommonUtil.parse_value_into_object(params.strip())))
                    elif re.search(r"^\s*\d+\s*-{1}\s*\d+\s*$", params):
                        start, end = params.replace(" ", "").split("-")
                        random_string = str(random.randrange(int(start), int(end), 1))
                    elif "," in params:
                        list_of_params = params.split(",")
                        random_string = random_string_generator(
                            list_of_params[0].strip(),
                            int(list_of_params[1].strip()),
                        )
                    else:
                        if params.strip() == "":
                            random_string = random_string_generator()
                        else:
                            random_string = random_string_generator(params.strip())

                else:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        'Wrong format provided. The correct for %|random_data()|% is below\n' +
                        '%|random_data( [False , "a", True] )|%\n%|random_data(100-200)|%',
                        3,
                    )
                    return "zeuz_failed"

                generated_value = random_string

            elif var_name.startswith("random_string"):    # Todo: Remove this variable 3 months later from 18 January, 2022
                CommonUtil.ExecLog(
                    "",
                    '%|random_string()|% is deprecated. Use %|random_data()|% to get updated features. Example:\n'+
                    "%|random_data('nluc',15)|%\n%|random_data('n',5)|%",
                    3
                )
                return "zeuz_failed"

            elif var_name.lower().startswith("today") or var_name.startswith("currentEpochTime"):
                replaced = save_built_in_time_variable(var_name)
                if replaced in failed_tag_list:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "No such date variable named '"+var_name+"', user formats like %|today|% , %|today + 1d|% , %|today - 3m|% , %|today + 1w|%, %|today + 2y|% , %|currentEpochTime|% etc.",
                        3,
                    )
                    return "zeuz_failed"
                print(replaced)
                generated_value = replaced

            else:
                var_value = str(parse_variable(var_name))
                if var_value == "zeuz_failed":
                    # CommonUtil.ExecLog(sModuleInfo, "No such variable named '%s' in shared variables list" % var_name, 3)
                    return "zeuz_failed"
                else:
                    generated_value = var_value
            output += generated_value

        output += input

        return output

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def random_string_generator(pattern="nluc", size=10):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: random string generator", 0)
    try:
        pattern = pattern.lower().strip()
        punctuation = "`~!@#$%^&."
        chars = ""
        for index in range(0, len(pattern)):
            if pattern[index] == "n":
                chars += string.digits
            if pattern[index] == "l":
                chars += string.ascii_lowercase
            if pattern[index] == "u":
                chars += string.ascii_uppercase
            if pattern[index] == "c":
                chars += punctuation

        if chars == "":
            return "zeuz_failed"
        else:
            return "".join(random.choice(chars) for _ in range(size))
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


# Validating text from an element given information regarding the expected text
def Compare_Variables(step_data):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: Compare_Variables", 0)
    try:
        pass_count = 0
        fail_count = 0
        variable_list1 = []
        variable_list2 = []
        result = []
        modifier = False
        for each_step_data_item in step_data[0]:
            if (
                each_step_data_item[1] == "compare"
                or each_step_data_item[1] == "element parameter"
                or "optional parameter" in each_step_data_item[1]
            ):
                if "%|" in each_step_data_item[0].strip():
                    previous_name = each_step_data_item[0].strip()
                    new_name = get_previous_response_variables_in_strings(
                        each_step_data_item[0].strip()
                    )
                    tuple1 = ("Variable", "'%s'" % previous_name, new_name)
                else:
                    tuple1 = ("Text", "", each_step_data_item[0].strip())
                variable_list1.append(tuple1)

                if "%|" in each_step_data_item[2].strip():
                    previous_name = each_step_data_item[2].strip()
                    new_name = get_previous_response_variables_in_strings(
                        each_step_data_item[2].strip()
                    )
                    tuple2 = ("Variable", "'%s'" % previous_name, new_name)
                else:
                    tuple2 = ("Text", "", each_step_data_item[2].strip())
                variable_list2.append(tuple2)
            elif each_step_data_item[1] == "action":  # Action line
                if each_step_data_item[2].strip().lower() == "is in":
                    CommonUtil.ExecLog(
                        sModuleInfo, "Using 'is in' instead of exact match", 1
                    )
                    modifier = True  # Changes how we compare

        for i in range(0, len(variable_list1)):
            if (
                modifier == False
                and variable_list1[i][2].strip() == variable_list2[i][2].strip()
            ):  # Straight up compare
                result.append(True)
                pass_count += 1
            elif (
                modifier and variable_list1[i][2] in variable_list2[i][2]
            ):  # Var 1 is IN var 2, if modifier set
                result.append(True)
                pass_count += 1
            elif (
                modifier and variable_list2[i][2] in variable_list1[i][2]
            ):  # Var 2 is IN var 1 (Whichever way the user made it), if modifier set
                result.append(True)
                pass_count += 1
            else:
                result.append(False)
                fail_count += 1

        CommonUtil.ExecLog(sModuleInfo, "### Variable Comparison Results ###", 1)
        CommonUtil.ExecLog(sModuleInfo, "Matched Variables: %d" % pass_count, 1)
        CommonUtil.ExecLog(sModuleInfo, "Not Matched Variables: %d" % fail_count, 2)

        for i in range(0, len(variable_list1)):
            if result[i] == True:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Item %d. %s %s - %s :: %s %s - %s : Matched"
                    % (
                        i + 1,
                        variable_list1[i][0],
                        variable_list1[i][1],
                        variable_list1[i][2],
                        variable_list2[i][0],
                        variable_list2[i][1],
                        variable_list2[i][2],
                    ),
                    1,
                )
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Item %d. %s %s - %s :: %s %s - %s : Not Matched"
                    % (
                        i + 1,
                        variable_list1[i][0],
                        variable_list1[i][1],
                        variable_list1[i][2],
                        variable_list2[i][0],
                        variable_list2[i][1],
                        variable_list2[i][2],
                    ),
                    3,
                )

        if fail_count > 0:
            CommonUtil.ExecLog(
                sModuleInfo, "Error: %d item(s) did not match" % fail_count, 3
            )
            return "zeuz_failed"
        else:
            return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


# Validating partial text from an element given information regarding the expected text


def Compare_Partial_Variables(step_data):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: Compare_Partial_Variables", 0)
    try:
        pass_count = 0
        fail_count = 0
        variable_list1 = []
        variable_list2 = []
        result = []
        # modifier = False
        for each_step_data_item in step_data[0]:
            if (
                each_step_data_item[1] == "compare"
                or each_step_data_item[1] == "element parameter"
                or "optional parameter" in each_step_data_item[1]
            ):
                if "%|" in each_step_data_item[0].strip():
                    previous_name = each_step_data_item[0].strip()
                    new_name = get_previous_response_variables_in_strings(
                        each_step_data_item[0].strip()
                    )
                    tuple1 = ("Variable", "'%s'" % previous_name, new_name)
                else:
                    tuple1 = ("Text", "", each_step_data_item[0].strip())
                variable_list1.append(tuple1)

                if "%|" in each_step_data_item[2].strip():
                    previous_name = each_step_data_item[2].strip()
                    new_name = get_previous_response_variables_in_strings(
                        each_step_data_item[2].strip()
                    )
                    tuple2 = ("Variable", "'%s'" % previous_name, new_name)
                else:
                    tuple2 = ("Text", "", each_step_data_item[2].strip())
                variable_list2.append(tuple2)

        for i in range(0, len(variable_list1)):
            if (
                variable_list1[i][2] in variable_list2[i][2]
            ):  # Var 1 is IN var 2, if modifier set
                result.append(True)
                pass_count += 1
            elif (
                variable_list2[i][2] in variable_list1[i][2]
            ):  # Var 2 is IN var 1 (Whichever way the user made it), if modifier set
                result.append(True)
                pass_count += 1
            else:
                result.append(False)
                fail_count += 1

        CommonUtil.ExecLog(sModuleInfo, "###Variable Comparison Results###", 1)
        CommonUtil.ExecLog(sModuleInfo, "Matched Partial Variables: %d" % pass_count, 1)
        CommonUtil.ExecLog(sModuleInfo, "Not Matched Variables: %d" % fail_count, 1)

        for i in range(0, len(variable_list1)):
            if result[i] == True:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Item %d. %s %s - %s :: %s %s - %s : Matched"
                    % (
                        i + 1,
                        variable_list1[i][0],
                        variable_list1[i][1],
                        variable_list1[i][2],
                        variable_list2[i][0],
                        variable_list2[i][1],
                        variable_list2[i][2],
                    ),
                    1,
                )
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Item %d. %s %s - %s :: %s %s - %s : Not Matched"
                    % (
                        i + 1,
                        variable_list1[i][0],
                        variable_list1[i][1],
                        variable_list1[i][2],
                        variable_list2[i][0],
                        variable_list2[i][1],
                        variable_list2[i][2],
                    ),
                    3,
                )

        if fail_count > 0:
            CommonUtil.ExecLog(
                sModuleInfo, "Error: %d item(s) did not match" % fail_count, 3
            )
            return "zeuz_failed"
        else:
            return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


# Validating text from an element given information regarding the expected text
def Compare_Lists_or_Dicts(step_data):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: Compare_Lists", 0)
    try:
        pass_count = 0
        fail_count = 0
        extra_count = 0
        variable_list1 = []
        variable_list2 = []
        result = []
        taken = []
        list1_name = ""
        list2_name = ""
        ignore_extra = True
        both_list = False
        match_by_index = False
        check_exclusion = False
        check_subset = False

        for each_step_data_item in step_data[0]:
            if (
                each_step_data_item[1] == "compare"
                or each_step_data_item[1] == "element parameter"
                or "optional parameter" in each_step_data_item[1]
            ):
                list1_name = each_step_data_item[0]
                list2_name = each_step_data_item[2]
            if each_step_data_item[1] == "action":
                action_type = str(each_step_data_item[2]).lower().strip()
                if action_type.startswith("exact match"):
                    ignore_extra = False
                if action_type.startswith("match by index"):
                    match_by_index = True
                if action_type.startswith("excludes"):
                    check_exclusion = True
                if action_type.startswith("subset"):
                    check_subset = True

        if list1_name == "" or list2_name == "":
            CommonUtil.ExecLog(
                sModuleInfo,
                "Error parsing data set. Expected Field and Value fields to be set",
                3,
            )
            return "zeuz_failed"

        if check_subset:
            list1 = CommonUtil.parse_value_into_object(list1_name)
            list2 = CommonUtil.parse_value_into_object(list2_name)
            if not isinstance(list1, list) or not isinstance(list2, list):
                CommonUtil.ExecLog(sModuleInfo, "To check subset both the variable should be list", 3)
                return "zeuz_failed"
            if list1 == list2:
                CommonUtil.ExecLog(sModuleInfo, "2nd list is equal to the 1st list", 1)
                return "passed"
            if all(x in list1 for x in list2):
                CommonUtil.ExecLog(sModuleInfo, "2nd list is a subset of 1st list", 1)
                return "passed"
            else:
                CommonUtil.ExecLog(sModuleInfo, "2nd list is not a subset of 1st list", 1)
                return "zeuz_failed"

        list1 = Get_List_from_Shared_Variables(list1_name)
        list2 = Get_List_from_Shared_Variables(list2_name)

        if list1 in failed_tag_list or list2 in failed_tag_list:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Error converting Shared Variable in Field or Value fields to strings",
                3,
            )
            return "zeuz_failed"

        found_list = []
        not_found_list1 = []
        not_found_list2 = []

        if isinstance(list1, list) and isinstance(
            list2, list
        ):  # if both are list not dict
            both_list = True
            variable_list1 = list1
            variable_list2 = list2

            if check_exclusion:
                for each in list2:
                    if each in list1:
                        found_list.append(each)
            elif not match_by_index:
                for each in list1:
                    if each in list2:
                        found_list.append(each)
                        pass_count += 1
                    else:
                        not_found_list1.append(each)
                        fail_count += 1

                for each in list2:
                    if each not in list1:
                        not_found_list2.append(each)
            else:
                for cnt in range(len(list1)):
                    if list1[cnt] == list2[cnt]:
                        found_list.append(list1[cnt])
                        pass_count += 1
                    else:
                        not_found_list2.append(list1[cnt])
                        not_found_list1.append(list2[cnt])
                        fail_count += 1

        else:  # if both are dict
            for key in list1:
                if key in list2:
                    if key not in taken:
                        new_tuple = (key, list1[key])
                        variable_list1.append(new_tuple)
                        new_tuple = (key, list2[key])
                        variable_list2.append(new_tuple)
                        taken.append(key)
                        if (
                            str(list1[key]).lower().strip()
                            == str(list2[key]).lower().strip()
                        ):
                            pass_count += 1
                            result.append("pass")
                        else:
                            fail_count += 1
                            result.append("fail")
                else:
                    if key not in taken:
                        new_tuple = (key, list1[key])
                        variable_list1.append(new_tuple)
                        new_tuple = (key, "N/A")
                        variable_list2.append(new_tuple)
                        extra_count += 1
                        result.append("extra")
                        taken.append(key)

            for key in list2:
                if key in list1:
                    if key not in taken:
                        new_tuple = (key, list1[key])
                        variable_list1.append(new_tuple)
                        new_tuple = (key, list2[key])
                        variable_list2.append(new_tuple)
                        taken.append(key)
                        if (
                            str(list1[key]).lower().strip()
                            == str(list2[key]).lower().strip()
                        ):
                            pass_count += 1
                            result.append("pass")
                        else:
                            fail_count += 1
                            result.append("fail")
                else:
                    if key not in taken:
                        new_tuple = (key, "N/A")
                        variable_list1.append(new_tuple)
                        new_tuple = (key, list2[key])
                        variable_list2.append(new_tuple)
                        extra_count += 1
                        result.append("extra")
                        taken.append(key)

        if check_exclusion:
            if len(found_list) > 0:
                CommonUtil.ExecLog(
                    sModuleInfo, "Match found for items: %s" % found_list, 3
                )
                return "zeuz_failed"
            else:
                CommonUtil.ExecLog(sModuleInfo, "No match found", 1)
                return "passed"

        CommonUtil.ExecLog(
            sModuleInfo,
            "###Comparison Results of List '%s' and List '%s'###"
            % (list1_name, list2_name),
            1,
        )
        CommonUtil.ExecLog(sModuleInfo, "Matched Variables: %d" % pass_count, 1)
        CommonUtil.ExecLog(sModuleInfo, "Not Matched Variables: %d" % fail_count, 1)
        CommonUtil.ExecLog(sModuleInfo, "Extra Variables: %d" % extra_count, 1)

        if not both_list:
            for i in range(0, len(variable_list1)):
                if result[i] == "pass":
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Item %d. Variable Name : %s :: %s - %s : Matched"
                        % (
                            i + 1,
                            variable_list1[i][0],
                            variable_list1[i][1],
                            variable_list2[i][1],
                        ),
                        1,
                    )
                elif result[i] == "fail":
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Item %d. Variable Name : %s :: %s - %s : Not Matched"
                        % (
                            i + 1,
                            variable_list1[i][0],
                            variable_list1[i][1],
                            variable_list2[i][1],
                        ),
                        3,
                    )
                else:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Item %d. Variable Name : %s :: %s - %s : Extra"
                        % (
                            i + 1,
                            variable_list1[i][0],
                            variable_list1[i][1],
                            variable_list2[i][1],
                        ),
                        2,
                    )
        else:
            count = len(found_list)
            for i in range(0, len(found_list)):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Item %d. Matched Element: '%s' found in both list '%s' and list '%s'"
                    % (i + 1, found_list[i], list1_name, list2_name),
                    1,
                )
            for i in range(0, len(not_found_list1)):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Item %d. Not Matched Element: '%s' found in list '%s' but not in list '%s'"
                    % (count + i + 1, not_found_list1[i], list1_name, list2_name),
                    3,
                )
            count += len(not_found_list1)
            for i in range(0, len(not_found_list2)):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Item %d. Not Matched Element: '%s' found in list '%s' but not in list '%s'"
                    % (count + i + 1, not_found_list2[i], list2_name, list1_name),
                    3,
                )
        if fail_count > 0:
            CommonUtil.ExecLog(
                sModuleInfo, "Error: %d item(s) did not match" % fail_count, 3
            )
            return "zeuz_failed"
        else:
            if extra_count > 0 and ignore_extra == False:
                CommonUtil.ExecLog(
                    sModuleInfo, "Error: %d item(s) extra found" % extra_count, 3
                )
                return "zeuz_failed"
            else:
                return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


# Method to initialize an empty list
def Initialize_List(step_data):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: Initialize_List", 0)
    try:
        if len(step_data) != 1:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Error parsing data set. Too many rows. Expected only the action row.",
                3,
            )
            return "zeuz_failed"
        else:
            list_name = str(step_data[0][0][2]).lower().strip()
            new_list = []
            result = Set_Shared_Variables(list_name, new_list)
            if result in failed_tag_list:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Could not initialize empty list named %s" % list_name,
                    3,
                )
                return "zeuz_failed"
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Successfully initialized empty list named %s" % list_name,
                    0,
                )
                return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


##Method to randomize a given list
def Randomize_List(step_data):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: Randomize_List", 0)
    try:
        if len(step_data) != 1:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Error parsing data set. Too many rows. Expected only the action row.",
                3,
            )
            return "zeuz_failed"
        else:
            original_list_name = str(step_data[0][0][2]).lower().strip()
            if not Test_Shared_Variables(original_list_name):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "List named '%s' is not found in shared variable"
                    % original_list_name,
                    3,
                )
            original_list = Get_Shared_Variables(original_list_name)
            randomized_list = random.sample(original_list, len(original_list))
            result = Set_Shared_Variables(original_list_name, randomized_list)
            if result in failed_tag_list:
                CommonUtil.ExecLog(
                    sModuleInfo, "Could not randomize list named %s" % original_list, 3
                )
                return "zeuz_failed"
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Successfully randomized list named %s" % original_list,
                    0,
                )
                return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


# Method to initialize an empty dict
def Initialize_Dict(step_data):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: Initialize_List", 0)
    try:
        if len(step_data) != 1:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Error parsing data set. Too many rows. Expected only the action row.",
                3,
            )
            return "zeuz_failed"
        else:
            list_name = str(step_data[0][0][2]).lower().strip()
            new_list = collections.OrderedDict()
            result = Set_Shared_Variables(list_name, new_list)
            if result in failed_tag_list:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Could not initialize empty dict named %s" % list_name,
                    3,
                )
                return "zeuz_failed"
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Successfully initialized empty dict named %s" % list_name,
                    0,
                )
                return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def Clean_Up_Shared_Variables(run_id):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Function: clean up shared variables", 0)
    try:
        global shared_variables
        temp = {}
        for var in shared_variables:
            if var in CommonUtil.global_var and CommonUtil.global_var[var] == run_id:
                temp[var] = shared_variables[var]
        shared_variables = temp
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def _plain_data(value, seen=None):
    """Share ordinary results, never functions, browser aliases or their containers."""
    if type(value) in (str, bytes, int, float, bool, type(None)):
        return True
    if type(value) not in (list, tuple, dict, collections.OrderedDict, collections.deque, set, frozenset):
        return False
    if seen is None:
        seen = set()
    if id(value) in seen:
        return True
    seen.add(id(value))
    if isinstance(value, dict) and not all(_plain_data(k, seen) for k in value):
        return False
    items = value.values() if isinstance(value, dict) else value
    return all(_plain_data(item, seen) for item in items)


def clear_journey_variables():
    # Break function -> globals -> function cycles as soon as this worker retires.
    getattr(_browser_local, "namespace", {}).clear()
    CommonUtil.browser_map_codes.__dict__.clear()
    _browser_local.__dict__.clear()


def _pin_python_objects(value, memo, seen):
    """Copy container structure without cloning live clients, modules or functions."""
    if type(value) in (str, bytes, int, float, bool, type(None)):
        return
    if not isinstance(value, _CONTAINERS):
        memo[id(value)] = value
        return
    if id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, Mapping):
        for key in value:
            _pin_python_objects(key, memo, seen)
        value = value.values()
    for item in value:
        _pin_python_objects(item, memo, seen)


_publish_lock = threading.Lock()


class _JourneyGlobals(dict):
    """Keep exec's globals identity, isolating mutable inputs only on first use."""

    def refresh(self, before, private):
        self.clear()
        self.update(before)
        self.lazy = {key: id(before[key]) for key in before.keys() - private.keys() - _BROWSER_KEYS}
        self.hidden = set()
        self.memo = {}

    def __getitem__(self, key):
        value = super().__getitem__(key)
        if self.lazy.pop(key, None) == id(value):
            try:
                value = self[key] = _isolated_input(key, value, self.memo)
            except KeyError:
                self.hidden.add(key)
                del self[key]
                raise
        return value

    # dict's C-level helpers bypass __getitem__, exposing the shared originals.
    get = MutableMapping.get
    setdefault = MutableMapping.setdefault
    pop = MutableMapping.pop

    def keys(self):
        # dict(scope) requests every value. Remove foreign aliases before
        # iterating, so a hidden key cannot invalidate the iterator.
        for key in tuple(self.lazy):
            self.get(key)
        return super().keys()

    def items(self):
        self.keys()
        return super().items()

    def values(self):
        self.keys()
        return super().values()

    def __iter__(self):
        return super().__iter__()  # Make dict(scope) use the mapping protocol too.

    def popitem(self):
        if self:
            self[next(reversed(self))]
        return super().popitem()

    def copy(self):
        return dict(self)


def _merge_changes(original, value, current):
    """Apply one worker's additions and edits to the latest published data."""
    if type(current) is not type(original) or type(value) is not type(original):
        return value
    if isinstance(value, (list, collections.deque)):
        if len(value) >= len(original) and all(a == b for a, b in zip(original, value)):
            merged = current.copy()
            merged.extend(islice(value, len(original), None))
            return merged
    elif isinstance(value, set):
        return (current - (original - value)) | (value - original)
    elif isinstance(value, dict):
        merged = current.copy()
        for key in original.keys() - value.keys():
            merged.pop(key, None)
        for key, item in value.items():
            if key not in original:
                merged[key] = item
            elif item != original[key]:
                merged[key] = _merge_changes(original[key], item, current.get(key))
        return merged
    return value


@contextmanager
def python_variables():
    """Functions retain their globals dict. Refresh that same dict on each action."""
    if not browser_processes.parallel():
        yield shared_variables
        return

    if hasattr(_browser_local, "active"):
        yield _browser_local.active
        return
    values = _browser_local.__dict__.setdefault("namespace", _JourneyGlobals())
    private = _browser_local.__dict__.setdefault("private", {})
    store = shared_variables
    before = _journey_inputs(store, private)
    values.refresh(before, private)
    _browser_local.active = values
    try:
        yield values
    finally:
        del _browser_local.active
        memo, values.memo = values.memo, {}
        if store is shared_variables and not browser_processes.action_cancelled():
            _publish_variables(store, private, before, values, memo)


def _publish_variables(store, private, before, values, memo):
    for key in before.keys() - dict.keys(values) - values.hidden:
        if key in private:
            del private[key]
            continue
        target = _variables_for(key) if key in _BROWSER_KEYS else store
        if target.get(key) is before[key]:
            target.pop(key, None)
    published = {}
    for key, value in dict.items(values):
        if key in before and value is before[key]:
            continue
        if key not in _BROWSER_KEYS:
            if not _plain_data(value):
                private[key] = value
                continue
            mutation = key in before and memo.get(id(before[key]), before[key]) is value
            if mutation:
                try:
                    if value == before[key]:
                        continue
                except RecursionError:
                    pass  # Self-referential containers cannot compare by value.
            # A function may retain the original list after this action.
            value = copy.deepcopy(value, published)
            if mutation:
                with _publish_lock:
                    current = store.get(key)
                    if current is not before[key]:
                        try:
                            value = _merge_changes(before[key], value, current)
                        except RecursionError:
                            pass  # Cyclic containers have no unambiguous merge.
                    store[key] = value
                continue
        private.pop(key, None)
        target = _variables_for(key) if key in _BROWSER_KEYS else store
        target[key] = value


def _journey_inputs(store, private):
    values = store.copy()
    for key in _BROWSER_KEYS:
        values.pop(key, None)
    values.update(private)
    values.update(_variables_for("selenium_driver"))
    return values


def Shared_Variable_Export():
    if not browser_processes.parallel():
        return shared_variables
    if hasattr(_browser_local, "active"):
        return _browser_local.active.copy()
    private = getattr(_browser_local, "private", {})
    snapshot = _JourneyGlobals()
    snapshot.refresh(_journey_inputs(shared_variables, private), private)
    return snapshot


def save_built_in_time_variable(string):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:

        datetime_format = "%Y-%m-%d"

        if "(" in string:
            splitted_list = string.split("(")
            string = splitted_list[0]
            datetime_format_user_input = splitted_list[1].split(")")[0]
            datetime_format = generate_datetime_format(datetime_format_user_input)

        input = str(string).lower().strip()

        if input == "currentepochtime":
            return int(time.time())
        elif input.startswith("today"):
            if os.name == "nt":
                datetime_format = datetime_format.replace("%-d", "%#d").replace("%-m", "%#m").replace("%-H", "%#H").replace("%-I", "%#I").replace("%-M", "%#M").replace("%-S", "%#S").replace("%-j", "%#j")

            if input.lower().strip() == "today":
                return datetime.today().strftime(datetime_format)
            elif "+" in input:
                l = input.split("+")
                if len(l) > 2:  # problem with input
                    return "zeuz_failed"
                else:
                    sign = "plus"
                    st = str(l[1]).strip()
                    parameter = st[-1]
                    number = int(st[:-1])
            elif "-" in input:
                l = input.split("-")
                if len(l) > 2:  # problem with input
                    return "zeuz_failed"
                else:
                    sign = "minus"
                    st = str(l[1]).strip()
                    parameter = st[-1]
                    number = int(st[:-1])
            else:
                return "zeuz_failed"

            if sign != "" and parameter != "":
                if sign == "minus":
                    number *= -1
                if parameter == "d":
                    return (datetime.today() + relativedelta(days=number)).strftime(
                        datetime_format
                    )
                elif parameter == "w":
                    return (datetime.today() + relativedelta(days=number * 7)).strftime(
                        datetime_format
                    )
                elif parameter == "m":
                    return (datetime.today() + relativedelta(months=number)).strftime(
                        datetime_format
                    )
                elif parameter == "y":
                    return (datetime.today() + relativedelta(years=number)).strftime(
                        datetime_format
                    )
                else:
                    return "zeuz_failed"
    except Exception as e:
        return CommonUtil.Exception_Handler(
            sys.exc_info(),
            UserMessage="Invalid Date Format, Error: %s Please Read the Action Help"
            % e,
        )


def generate_datetime_format(string):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        datetime_format = string

        datetime_format.strip()
        datetime_format = datetime_format.replace("MMM", "%b")
        datetime_format = datetime_format.replace("DD", "%d")
        datetime_format = datetime_format.replace("MM", "%m")
        datetime_format = datetime_format.replace("YYYY", "%Y")
        datetime_format = datetime_format.replace("YY", "%y")
        datetime_format = datetime_format.replace("HH", "%H")
        datetime_format = datetime_format.replace("hh", "%I")
        datetime_format = datetime_format.replace("mm", "%M")
        datetime_format = datetime_format.replace("SS", "%S")

        return datetime_format
    except Exception:
        CommonUtil.ExecLog(
            sModuleInfo,
            "Invalid datetime format, using the deafult '%Y-%m-%d' format",
            2,
        )
        return "%Y-%m-%d"

def Hide_Secretive_Text(text_value):
    zeuz_disable_var_print = CommonUtil.zeuz_disable_var_print
    if 'save into variable' in [v[0] for v in text_value]: # Save into variable action
        variable_name = [v[-1] for v in text_value if v[0] == 'save into variable'][0]
        if variable_name in zeuz_disable_var_print.keys():
            text_value = [(d[0],d[1],d[2]) if d[0] != 'data' else (d[0],d[1],"*****")for d in text_value]
    else: # All other actions
        all_cells =[]
        for row in text_value:
            for cell in row:
                for each_var in zeuz_disable_var_print:
                    if each_var in cell:
                        text_value = [('*****','dataset is hidden','*****')] 
                        break
          
    return text_value