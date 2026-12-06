"""
    Common Functions
    Function: Contains functions common to all modules, and helper functions for Sequential Actions

    Caveat: Functions common to multiple Built In Functions must have action names that are unique, because we search the common functions first, regardless of the module name passed by the user
"""

import difflib
import asyncio
import inspect, sys, time, collections, ftplib, os, ast, copy, csv, yaml, subprocess
import itertools
import platform
from pathlib import Path
try:
    from deepdiff import DeepDiff
    _deep = True
except:
    _deep = False
    print("DeepDiff could not be imported")
from pprint import pformat

from bs4 import BeautifulSoup
import requests
from premailer import transform
from html_diff import diff

from imap_tools import MailBox
import re
from typing import List, Any
import socket
import signal
import os


try:
    import xlwings as xw
except:
    pass
global sr
from Framework.Utilities import CommonUtil, ConfigModule, RequestFormatter
from Framework.Built_In_Automation.Shared_Resources import BuiltInFunctionSharedResources as sr

from Framework.Built_In_Automation.Sequential_Actions.sequential_actions import actions, sub_field_match
from Framework.Utilities.CommonUtil import passed_tag_list, failed_tag_list, skipped_tag_list
from Framework.Utilities.decorators import logger, deprecated
from Framework.Built_In_Automation.Shared_Resources import LocateElement
from Framework import MainDriverApi
from Framework.Utilities import FileUtilities
import datetime, random
import datefinder
import traceback
import json

import html
from selenium import webdriver
from appium.webdriver.webdriver import WebDriver as AppiumDriver
import time
from datetime import datetime

from datetime import timedelta
from .utility import send_email, check_latest_received_email, delete_mail, save_mail,random_mail_factory, is_temporary_mail_error
import re
import subprocess
months = [
    "Unknown",
    "January",
    "Febuary",
    "March",
    "April",
    "May",
    "Jun",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

unmask_characters = {
    "{{1}}": "(",
    "{{2}}": ")",
    "{{3}}": "[",
    "{{4}}": "]",
    "{{5}}": ",",
    "{{6}}": "#",
    "{{7}}": "'",
    "{{8}}": "%",
    "{{9}}": "|",
}

programming_logic_keywords = ["if else", "while loop", "for loop", "loop settings"]


MODULE_NAME = inspect.getmodulename(__file__)

temp_config = os.path.join(
    os.path.join(
        os.path.abspath(__file__).split("Framework")[0],
        os.path.join(
            "AutomationLog", ConfigModule.get_config_value("Advanced Options", "_file")
        ),
    )
)

def unmask_string(givenText):
    for e in list(unmask_characters.keys()):
        givenText = givenText.replace(e, unmask_characters[e])
    return givenText


def unmask_step_data(step_data):
    """
    unmasks the special characters sent from servers
    :param step_data:
    :return: new step data
    """
    try:
        new_step_data = []  # Create empty list that will contain the data sets
        for data_set in step_data:  # For each data set within step data
            new_data_set = []  # Create empty list that will have new data appended
            for row in data_set:  # For each row of the data set
                new_row = []
                for each in row:
                    new_row.append(unmask_string(each))
                new_data_set.append(
                    tuple(new_row)
                )  # Append list as tuple to data set list
            new_step_data.append(new_data_set)  # Append data set to step data
        return new_step_data  # Step data is now clean and in the same format as it arrived in
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def sanitize(step_data):
    """ Sanitize step data Field and Sub-Field """
    """ Usage:
            Is to be used to allow users flexibility in their step data input, but allow the program to find key words
            :valid_chars: By default this function removes all characters. Specifying a string of characters here will skip removing them
            :clean_whitespace_only: If your function uses several characters, you can set this to True, to only clean up white space
            If the user surrounds their input with double quotes, all sanitizing will be skipped, and the surrounding quotes will be removed
    """

    try:
        # Set columns in the step data to sanitize (default is Field and Sub-Field only)
        column = [0, 1, 2]

        # Invalid character list (space and underscore hare handle separately)
        invalid_chars = r"!\"#$%&'()*+,-./:;<=>?@[\]^`{|}~"

        # Adjust invalid character list, based on function input

        new_step_data = []  # Create empty list that will contain the data sets
        for data_set in step_data:  # For each data set within step data
            new_data_set = []  # Create empty list that will have new data appended
            for row in data_set:  # For each row of the data set
                new_row = list(row)  # Copy tuple of row as list, so we can change it
                # for i in column:  # Sanitize the specified columns
                #     if (
                #         str(new_row[i])[:1] == '"' and str(new_row[i])[-1:] == '"'
                #     ):  # String is within double quotes, indicating it should not be changed
                #         # new_row[i] = str(new_row[i])[
                #         #     1 : len(new_row[i]) - 1
                #         # ]  # Remove surrounding quotes
                #         continue  # Do not change string

                    # new_row[i] = new_row[i].replace("  ", " ")  # Double space to single space
                    # new_row[i] = new_row[i].strip()  # Remove leading and trailing whitespace
                new_data_set.append(
                    tuple(new_row)
                )  # Append list as tuple to data set list
            new_step_data.append(new_data_set)  # Append data set to step data
        return new_step_data  # Step data is now clean and in the same format as it arrived in
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def verify_step_data(step_data):
    """ Verify step data is valid """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        data_set_index = 0
        for data_set in step_data:
            data_set_index += 1
            module_test = False
            field_text = False

            # Check each data set
            if len(data_set) == 0:
                CommonUtil.ExecLog(
                    sModuleInfo, "Data set %d cannot be empty" % data_set_index, 3
                )
                return "zeuz_failed"

            # Check each row
            action = False  # used to ensure there is an action for each data set
            for row in data_set:
                if len(row[0]) == 0:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Field for data set %d cannot empty: %s"
                        % (data_set_index, str(row)),
                        3,
                    )
                    return "zeuz_failed"
                elif len(row[1]) == 0:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Sub-Field for data set %d cannot empty: %s"
                        % (data_set_index, str(row)),
                        3,
                    )
                    return "zeuz_failed"
                elif (
                    not sub_field_match(str(row[1]).lower().strip())
                ):  # Check against list of allowed Sub-Fields
                    if (
                        "action" not in row[1]
                        and str(row[1]).strip().lower()
                        not in programming_logic_keywords
                    ):  #!!! Temporary until module handling is all moved into it's own function
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Sub-Field for data set %d contains invalid data: %s"
                            % (data_set_index, str(row)),
                            3,
                        )
                        return "zeuz_failed"

                # Make sure Sub-Field has a module name
                if "action" in row[1]:  # Only apply to actions rows
                    action = True
                    if "custom" in row[1] or "conditional" in row[1] or "loop action":
                        continue  # Skip custom actions - they do not require a module
                    for action_index in actions:
                        if (
                            actions[action_index]["module"] in row[1]
                        ):  # If one of the modules is in the Sub-Field
                            module_name = actions[action_index][
                                "module"
                            ]  # Save this for the "Field" check below
                            module_test = True  # Flag it's good
                            break
                    if module_test == False:
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Sub-Field for data set %d is missing a module name: %s"
                            % (data_set_index, str(row)),
                            3,
                        )
                        return "zeuz_failed"

                # Make sure Field has a valid action call
                if (
                    "action" in row[1]
                ):  # Loop action, do not check because there could be different formats
                    continue
                elif str(row[1]).lower().strip() in programming_logic_keywords:
                    action = True
                    continue
                elif (
                    "custom" in row[1]
                ):  # Skip custom actions - they do not execute like other actions
                    continue
                elif (
                    "action" in row[1] and "conditional" not in row[1]
                ):  # Only apply to actions rows
                    for action_index in actions:
                        if (
                            (
                                actions[action_index]["name"] == row[0]
                                and actions[action_index]["module"] == module_name
                            )
                            or (
                                actions[action_index]["name"] == row[0]
                                and actions[action_index]["module"] == "common"
                            )
                            or str(row[0]).startswith("%|")
                        ):  # If one of the action names in the Field
                            field_text = True  # Flag it's good
                            break
                    if field_text == False:
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Field for data set %d contains invalid data: %s"
                            % (data_set_index, str(row)),
                            3,
                        )
                        return "zeuz_failed"

                # Make sure recall result row contains valid commands and shared variables
                elif row[1] == "result":
                    if row[0].strip().lower() not in ("store", "recall"):
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Field for data set %d contains invalid data: %s - expected either 'recall' or 'store'"
                            % (data_set_index, str(row)),
                            3,
                        )
                        return "zeuz_failed"
                    elif (
                        row[0].strip().lower() == "recall"
                        and "%|" not in row[2].strip()
                    ):
                        CommonUtil.ExecLog(
                            sModuleInfo,
                            "Field for data set %d contains invalid data: %s - expected Shared Variable in the proper format. Eg: %%|VAR|%%"
                            % (data_set_index, str(row)),
                            3,
                        )
                        return "zeuz_failed"

            # Make sure each data set has an action row
            if action == False:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Data set %d is missing an action line, or it's misspelled"
                    % data_set_index,
                    3,
                )
                return "zeuz_failed"

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def check_action_types(module, step_data):
    """ Check for a specific module in the step data type and return true/false """
    # To be used when we don't have a dependency, and need to know the type of actions the user have specified

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    for data_set in step_data:
        for row in data_set:
            subfield = row[1].lower()
            if module in subfield:
                return True
    return False


def adjust_element_parameters(step_data, platforms):
    """ Strip out element parameters that do not match the dependency """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    # Get saved dependency and verify if we have the correct dependency
    if sr.Test_Shared_Variables("dependency") == False:  # No dependency at all
        if check_action_types("Mobile", step_data) == True:
            CommonUtil.ExecLog(
                sModuleInfo,
                "No dependency set - functions may not work properly if step data contains platform names",
                3,
            )
            return "zeuz_failed"
        else:
            CommonUtil.ExecLog(sModuleInfo, "Not a mobile Test Case", 0)
            return step_data  # Return unmodified
    else:  # Have dependency
        dependency = sr.Get_Shared_Variables("dependency")  # Save locally
        if "Mobile" not in dependency:  # We have a dependency, but not a mobile, so we don't need to do anything
            if check_action_types("Mobile", step_data) == False:  # No mobile actions in step data
                CommonUtil.ExecLog(sModuleInfo, "Not a mobile Test Case", 0)
                return step_data
            else:  # Mobile actions in step data
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Mobile (Appium) actions found in Step Data, but no Mobile dependency set",
                    3,
                )
                return "zeuz_failed"  # Return unmodified

    new_step_data = []  # Create empty list that will contain the data sets
    for data_set in step_data:  # For each data set within step data
        new_data_set = []  # Create empty list that will have new data appended
        for row in data_set:  # For each row of the data set
            new_row = list(row)  # Copy tuple of row as list, so we can change it

            # Special handling of "id"
            for id_adj_row in data_set:  # Find if this is an appium test step
                if "appium" in id_adj_row[1]:  # Yes, so adjust
                    if new_row[0] == "id" and dependency["Mobile"].lower() == "android":  # If user specifies id, they likely mean "resource-id"
                        new_row[0] = "resource-id"
                        new_row[2] = "*" + new_row[2]
                    elif new_row[0] == "id" and dependency["Mobile"].lower() == "ios":
                        new_row[0] = "accessibility id"  # If user specifies id, they likely mean "resource-id"
                    elif new_row[0] == "text or name" and dependency["Mobile"].lower() == "android":  # If user specifies id, they likely mean "resource-id"
                        new_row[0] = "text"
                    elif new_row[0] == "text or name" and dependency["Mobile"].lower() == "ios":
                        new_row[0] = "name"  # If user specifies id, they likely mean "resource-id"

            # Remove any element parameter that doesn't match the dependency
            if dependency["Mobile"].lower() in new_row[1]:  # If dependency matches this Sub-Field, then save it
                new_row[1] = (
                    new_row[1]
                    .replace(dependency["Mobile"].lower(), "")
                    .replace("  ", " ")
                    .strip()
                )  # Remove word and clean up spaces
                new_data_set.append(tuple(new_row))  # Append list as tuple to data set list
            else:  # This dependency doesn't match. Figure out if this is an element parameter we don't want, or any other row we do want
                b = False
                for p in platforms:  # For each platform
                    if p in new_row[1]:  # If one of the platforms matches (we already found the one we want above, so this is for anything we don't want), then we don't want it
                        b = True
                if b == False:  # This row did not match unwanted platforms, so we keep it
                    new_data_set.append(tuple(new_row))  # Append list as tuple to data set list

        new_step_data.append(new_data_set)  # Append data set to step data

    return new_step_data  # Return cleaned step_data that contains only the element paramters we are interested in


def get_module_and_function(action_name, action_sub_field):
    """ Function to split module from the action name, and with the action name tries to find the corrosponding function name """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    function = ""
    module = ""
    try:
        action_list = action_sub_field.split(
            " "
        )  # Split sub-field, so we can get moudle name from step data
        if len(action_list) > 1:  # Should be at least two words in the sub-field
            # Find the function matching the module (decide later if we need it or not)
            for item in action_list:  # Loop through split string
                for action_index in actions:
                    if (
                        actions[action_index]["module"] == item
                    ):  # Found the matching module
                        module = item  # Save it
                        break
                if module != "":
                    break

            # Check if this action is a common action, so we can modify the module accordingly
            for i in actions:
                if (
                    actions[i]["module"] == "common"
                    and actions[i]["name"] == action_name
                ):
                    # Now we'll overwrite the module with the common module, and continue as normal
                    original_module = module
                    module = "common"  # Set module as common
                    function = actions[i]["function"]  # Save function
                    screenshot = actions[i]["screenshot"]  # Save screenshot
                    return (
                        module,
                        function,
                        original_module,
                        screenshot,
                    )  # Return module and function name

            for i in actions:  # For each dictionary in the dictionary
                if (
                    actions[i]["module"] == module
                    and actions[i]["name"] == action_name
                ):  # Module and action name match
                    function = actions[i]["function"]  # Save function
                    screenshot = actions[i]["screenshot"]  # Save screenshot
                    return (
                        module,
                        function,
                        "",
                        screenshot,
                    )  # Return module and function name

            CommonUtil.ExecLog(
                sModuleInfo, "Could not find module or action_name is invalid", 3
            )
            return (
                "",
                "",
                "",
                "",
            )  # Should never get here if verify_step_data() works properly
        # Not enough words in the Sub-Field
        else:
            return "", "", "", ""  # Error handled in calling function
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def shared_variable_to_value(data_set):
    """ Look for any Shared Variable strings in step data, convert them into their values, and return """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    new_data = []  # Rebuild the data_set with the new variable (because it's a list of tuples which we can't update)

    skip_conversion_of_shared_variable_for_actions = [
        "if element exists",
        "optional loop settings",   # Dont delete this. this parameter should be dynamically captured with new data
        "loop settings",            # Dont delete this. this is older dataset. let it perform how it was designed
        "get parameter",            # This is selenium/appium object, need to retrieve in its non-string actual datatype
        "for loop action"
    ]

    try:
        for row in data_set:
            if str(row[1]).strip().lower() in skip_conversion_of_shared_variable_for_actions:
                new_data.append(row)
                continue
            data_row = list(row)
            for i in range(3):  # For each field (Field, Sub-Field, Value)
                while "%|" in data_row[i] and "|%" in data_row[i]:
                    CommonUtil.ExecLog(sModuleInfo, "Shared Variable: %s" % row[i], 0)
                    data_row[i] = sr.get_previous_response_variables_in_strings(data_row[i])
                    if data_row[i] == "zeuz_failed":
                        return "zeuz_failed"
            new_data.append(tuple(data_row))
        return new_data
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


### *********************************** Begin common built in functions *************************************** ###
# These functions are common with more than one of the BuiltInFunctions.py files (Selenium, Appium, REST, etc)
# How it works: We do not require the user to specify "common" in the action row. They just use whatever module they
# built the rest of the data set with, so as to make it easy for them. When action_handler() gets the data set, it
# first searches the actions dictionary for any common actions that match the name provided by the user. If found,
# it will remove the module the user specified, replace it with the "common" module, and continue as normal.


def step_result(data_set):
    """ Returns passed/failed in the standard format, when the user specifies it in the step data """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        action_value = ""
        for row in data_set:
            if row[0] == "step result" and row[1] == "action":
                action_value = row[2]
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

    if (
        action_value in failed_tag_list
    ):  # Convert user specified pass/fail into standard result
        return "zeuz_failed"
    elif action_value in skipped_tag_list:
        return "skipped"
    elif action_value in passed_tag_list:
        return "passed"
    else:
        CommonUtil.ExecLog(sModuleInfo, "Step Result action has invalid VALUE", 3)
        return "zeuz_failed"


def step_exit(data_set):
    """ Exits a Test Step wtih passed/failed in the standard format, when the user specifies it in the step data """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        action_value = ""
        msg = ""
        for left, mid, right in data_set:
            if left.lower().strip() == "step exit":
                action_value = right.strip().lower()
            elif left.strip().lower() == "message":
                msg = right

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

    if msg:
        CommonUtil.ExecLog(sModuleInfo, msg, 3 if "fail" in action_value else 1)
    if "fail" in action_value:
        return "zeuz_failed"
    elif "pass" in action_value:
        return "passed"
    else:
        CommonUtil.ExecLog(sModuleInfo, "Step Result action has invalid VALUE", 3)
        return "zeuz_failed"


def testcase_exit(data_set):
    """ Exits a Test Step wtih passed/failed in the standard format, when the user specifies it in the step data """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        action_value = ""
        for left, mid, right in data_set:
            if left.lower().strip() == "testcase exit":
                action_value = right.strip().lower()
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


    if "skip" in action_value:
        CommonUtil.testcase_exit = "Skipped"
        CommonUtil.ExecLog(sModuleInfo, "The testcase will be force Skipped", 2)
        return "passed"
    elif "fail" in action_value:
        CommonUtil.ExecLog(sModuleInfo, "The testcase will be force Failed", 2)
        CommonUtil.testcase_exit = "Failed"
        return "zeuz_failed"
    elif "pass" in action_value:
        CommonUtil.ExecLog(sModuleInfo, "The testcase will be force Passed", 2)
        CommonUtil.testcase_exit = "Passed"
        return "passed"
    elif "block" in action_value:
        CommonUtil.ExecLog(sModuleInfo, "The testcase will be force Blocked", 2)
        CommonUtil.testcase_exit = "Blocked"
        return "zeuz_failed"
    else:
        CommonUtil.ExecLog(sModuleInfo, "Step Result action has invalid VALUE", 3)
        return "zeuz_failed"


@logger
def Sleep(data_set):
    """ Sleep a specific number of seconds """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        seconds = float(data_set[0][2])
        CommonUtil.ExecLog(sModuleInfo, f"Sleeping for {seconds} seconds", 1)
        time.sleep(seconds)
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def _selenium_element_disappeared(data_set, driver, timeout):
    # An implicit wait would make every successful absence check wait for an element to appear.
    implicit_wait = driver.timeouts.implicit_wait
    if implicit_wait:
        driver.implicitly_wait(0)
    try:
        deadline = time.monotonic() + timeout
        while True:
            element = LocateElement.Get_Element(data_set, driver, single_attempt=True)
            if element in failed_tag_list or element == []:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(0.5, remaining))
    finally:
        if implicit_wait:
            driver.implicitly_wait(implicit_wait)


@logger
def Wait_For_Element(data_set):
    """ Continuously monitors an element for a specified amount of time and returns pass when it's state is changed """
    # Handles two types:
    # wait: Wait for element to appear/available
    # wait disable: Wait for element to disappear/hide

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    # Get webdriver
    if sr.Test_Shared_Variables("common_driver"):
        common_driver = sr.Get_Shared_Variables("common_driver")
    else:
        CommonUtil.ExecLog(
            sModuleInfo,
            "Could not dynamically locate correct driver. You either did not initiate it with a valid action that populates it, or you called this function with a module name that doesn't support this function",
            3,
        )
        return "zeuz_failed"

    try:
        wait_for_element_to_disappear = False
        timeout_duration = None
        for row in data_set:
            if row[1] == "action":
                if row[0] == "wait disable":
                    wait_for_element_to_disappear = True
                timeout_duration = float(row[2])

        if not wait_for_element_to_disappear:
            Element = LocateElement.Get_Element(data_set, common_driver, element_wait=timeout_duration)
            if Element not in failed_tag_list:  # Element found
                CommonUtil.ExecLog(sModuleInfo, "Element appeared", 1)
                return "passed"
            else:
                CommonUtil.ExecLog(sModuleInfo, "Element did not appear", 3)
                return "zeuz_failed"

        elif isinstance(common_driver, webdriver.Remote) and not isinstance(common_driver, AppiumDriver):
            if _selenium_element_disappeared(data_set, common_driver, timeout_duration):
                CommonUtil.ExecLog(sModuleInfo, "Element disappeared", 1)
                return "passed"
        else:
            start = time.time()
            while time.time() <= start + timeout_duration:
                Element = LocateElement.Get_Element(data_set, common_driver, element_wait=2.0)
                if Element in failed_tag_list:  # Element removed
                    CommonUtil.ExecLog(sModuleInfo, "Element disappeared", 1)
                    return "passed"
                time.sleep(timeout_duration/10)
        CommonUtil.ExecLog(sModuleInfo, "Element did not disappear", 3)
        return "zeuz_failed"

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def Save_Text(data_set):
    """ Save the text from the given element to shared variables under the variable name provided """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    # Get webdriver
    if sr.Test_Shared_Variables("common_driver"):
        common_driver = sr.Get_Shared_Variables("common_driver")
    else:
        CommonUtil.ExecLog(
            sModuleInfo,
            "Could not dynamically locate correct driver. You either did not initiate it with a valid action that populates it, or you called this function with a module name that doesn't support this function",
            3,
        )
        return "zeuz_failed"

    # Parse data set
    try:
        variable_name = ""
        for row in data_set:
            if row[1] == "action":
                variable_name = row[2]  # Save action Value as the shared variable name
        if variable_name == "":
            CommonUtil.ExecLog(
                sModuleInfo,
                "Missing variable name to save text as from Value field on action line",
                3,
            )
            return "zeuz_failed"
    except Exception:
        return CommonUtil.Exception_Handler(
            sys.exc_info(), None, "Error parsing data set"
        )

    # Find element
    Element = LocateElement.Get_Element(data_set, common_driver)
    if Element in failed_tag_list:
        CommonUtil.ExecLog(
            sModuleInfo, "Unable to locate your element with given data.", 3
        )
        return "zeuz_failed"

    try:
        # !!! Seems like a really round about way of just removing \n. Why not use replace()?
        element_text = Element.inner_text() if type(Element).__module__.startswith("playwright.") else Element.text
        list_of_element_text = element_text.split("\n")  # Split multi-line text
        visible_list_of_element_text = ""
        for each_text_item in list_of_element_text:  # For each line of text
            if each_text_item != "":
                # visible_list_of_element_text+=each_text_item # Append each line into one string
                tmp = [
                    c for c in each_text_item if 0 < ord(c) < 127
                ]  # Strip any binary characters
                visible_list_of_element_text += "".join(
                    tmp
                )  # Append each line into one string

        result = sr.Set_Shared_Variables(
            variable_name, visible_list_of_element_text
        )  # Save element text into shared variable using name given by user
        if result in failed_tag_list:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Value of Variable '%s' could not be saved" % variable_name,
                3,
            )
            return "zeuz_failed"
        else:
            CommonUtil.ExecLog(sModuleInfo, "Element text saved", 1)
            return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(
            sys.exc_info(), None, "Error reading and saving element text"
        )


@deprecated
@logger
def Compare_Variables(data_set):
    """ Compare shared variables / strings to each other """
    # Compares two variables from Field and Value on any line that is not the action line
    return sr.Compare_Variables([data_set])


@deprecated
@logger
def Compare_Partial_Variables(data_set):
    """ Compare shared variables / strings to eachother """
    # Compares two variables partially from Field and Value on any line that is not the action line
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    return sr.Compare_Partial_Variables([data_set])


@logger
def save_into_variable(data_set):
    """Save variable with native python type.

    Can also create/append/update a str, list or dictionary from the given data.

    Accepts any valid Python representation or JSON data.

    Args:
        data_set:
          data               | element parameter  | valid JSON string
          operation          | element parameter  | save/update
          extra operation    | optional parameter | length/no duplicate/ascending sort/descending sort
          save into variable | common action      | variable_name

    Returns:
        "passed" if success.
        "zeuz_failed" otherwise.
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:

        operation = "save"
        extra_operation = None
        variable_value = None
        variable_name = None

        try:
            for left, mid, right in data_set:
                left = left.strip().lower()
                if "extra operation" in left:
                    extra_operation = right.strip().lower()
                elif "operation" in left:
                    operation = right.strip().lower()
                elif "data" in left:
                    variable_value = CommonUtil.parse_value_into_object(right)
                elif "action" in mid:
                    variable_name = right.strip()
        except:
            CommonUtil.ExecLog(sModuleInfo, "Failed to parse data.", 3)
            traceback.print_exc()
            return "zeuz_failed"

        if operation == "save" or operation.replace(" ", "").replace("_", "") == "saveifnotdefined":
            pass
        elif operation == "append":
            var = sr.Get_Shared_Variables(variable_name)
            if (type(var), type(variable_value)) == (list, str):
                var += [variable_value]
            elif type(var) in (list, str):
                var += variable_value
            elif type(var) == dict:
                var.update(variable_value)
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    f"Invalid data type for 'append': {type(var)}. Must be either str, list or dict.",
                    1,
                )
                return "zeuz_failed"

            variable_value = var
        else:
            CommonUtil.ExecLog(sModuleInfo, f"Invalid operation. Supported operations: save/append", 3)
            return "zeuz_failed"

        try:
            if extra_operation:
                if "path" in extra_operation or "directory" in extra_operation:
                    variable_value = CommonUtil.path_parser(variable_value)
                elif "length" in extra_operation:
                    variable_value = len(variable_value)
                elif "no duplicate" in extra_operation:
                    variable_value = list(set(variable_value))
                elif "sort" in extra_operation or "shuffle" in extra_operation:
                    variable_value = sort_list(variable_value, extra_operation)
                elif "directory" in extra_operation or "path" in extra_operation:
                    variable_value = CommonUtil.path_parser(variable_value)
                elif "sum" in extra_operation:
                    s = 0
                    for i in variable_value:
                        try:
                            if isinstance(i, float) or isinstance(i, str) and "." in i:
                                s += float(i)
                            else:
                                s += int(i)
                        except:
                            continue
                    variable_value = s
        except:
            return CommonUtil.Exception_Handler(sys.exc_info())

        if not (operation.replace(" ", "").replace("_", "") == "saveifnotdefined" and sr.Test_Shared_Variables(variable_name)):
            sr.Set_Shared_Variables(variable_name, variable_value, print_variable=False)
            CommonUtil.prettify(variable_name, variable_value)
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def global_sleep(data_set):
    """Sets pre-sleep or post-sleep of an action. Node will sleep mentioned time before and after running the action
    Args:
        data_set:
          web              | pre sleep      | 0.5
          mobile           | post sleep     | 1.2
          web(click, text) | pre post sleep | 1
          global sleep     | common action  | global sleep
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        operation = "save"
        for left, mid, right in data_set:
            left = left.replace(" ","").lower()
            mid = mid.replace(" ","").lower()
            if any([i in left for i in ["web", "selenium"]]):
                if "_all_" not in CommonUtil.global_sleep["selenium"]:
                    CommonUtil.global_sleep["selenium"] = {"_all_":{}}
                if "pre" in mid:
                    CommonUtil.global_sleep["selenium"]["_all_"]["pre"] = float(right.strip())
                if "post" in mid:
                    CommonUtil.global_sleep["selenium"]["_all_"]["post"] = float(right.strip())
            if any([i in left for i in ["mobile", "appium"]]):
                if "_all_" not in CommonUtil.global_sleep["appium"]:
                    CommonUtil.global_sleep["appium"] = {"_all_":{}}
                if "pre" in mid:
                    CommonUtil.global_sleep["appium"]["_all_"]["pre"] = float(right.strip())
                if "post" in mid:
                    CommonUtil.global_sleep["appium"]["_all_"]["post"] = float(right.strip())
            if any([i in left for i in ["desktop"]]):
                if "_all_" not in CommonUtil.global_sleep["desktop"]:
                    CommonUtil.global_sleep["desktop"] = {"_all_":{}}
                if "pre" in mid:
                    CommonUtil.global_sleep["desktop"]["_all_"]["pre"] = float(right.strip())
                if "post" in mid:
                    CommonUtil.global_sleep["desktop"]["_all_"]["post"] = float(right.strip())
            if any([i in left for i in ["windows"]]):
                if "_all_" not in CommonUtil.global_sleep["windows"]:
                    CommonUtil.global_sleep["windows"] = {"_all_":{}}
                if "pre" in mid:
                    CommonUtil.global_sleep["windows"]["_all_"]["pre"] = float(right.strip())
                if "post" in mid:
                    CommonUtil.global_sleep["windows"]["_all_"]["post"] = float(right.strip())

        CommonUtil.ExecLog(sModuleInfo, f"Global sleeps are set as below:{CommonUtil.parse_value_into_object(CommonUtil.global_sleep)}", 1)
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


def sort_list(variable_value, extra_operation):
    dictionary = True if isinstance(variable_value, dict) else False
    index = 0
    for i in variable_value:
        if isinstance(i, list):
            variable_value[index] = sort_list(i, extra_operation)
        elif isinstance(i, dict):
            variable_value[index] = sort_list(i, extra_operation)
        else:
            try:
                return_when_error = variable_value
                if dictionary and (isinstance(variable_value[i], list) or isinstance(variable_value[i], dict)):
                    variable_value[i] = sort_list(variable_value[i], extra_operation)
                elif dictionary:
                    pass
                else:
                    if "descending" in extra_operation:
                        variable_value = sorted(variable_value, reverse=True)
                    elif "shuffle" in extra_operation:
                        random.shuffle(variable_value)
                    else:
                        variable_value = sorted(variable_value)
                    break
            except TypeError:
                CommonUtil.ExecLog(
                    "",
                    "Skipping the list %s\n" % str(variable_value) +
                    "Items inside your list should be of same datatype. Example:\n" +
                    "<list of numbers> [1,2,4,3.5]\n" +
                    "<list of strings> ['apple','cat','20.5']\n" +
                    "<list of lists> [ [1,2,4,3.5], ['apple','cat','20.5'] ]\n" +
                    "Above is a 2 Dimensional list but you can provide any n Dimensional list but the unit lists should have items of same datatype\n" +
                    "<list of dicts> [ {'name':'John', 'id':20}, {'name':'Mike', 'id':10} ]",
                    2
                )
                return return_when_error

        index += 1
    return variable_value


@logger
@deprecated
def Initialize_List(data_set):
    """ Prepares an empty list in shared variables """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    return sr.Initialize_List([data_set])


@logger
def Randomize_List(data_set):
    """ Prepares an empty list in shared variables """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    return sr.Randomize_List([data_set])


@logger
@deprecated
def Initialize_Dict(data_set):
    """ Prepares an empty dict in shared variables """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    return sr.Initialize_Dict([data_set])


@logger
@deprecated
def Compare_Lists_or_Dicts(data_set):
    """ Compare two lists stored in shared variables """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, 'Use our new improved action "Compare Data"', 2)
    return sr.Compare_Lists_or_Dicts([data_set])


def sanitize_json_dataset(data, ignore_keys, map_keys):
    if type(data) in (list, tuple):
        for d in data:
            sanitize_json_dataset(d, ignore_keys, map_keys)
    elif type(data) == dict:
        for key in list(data.keys()):
            if key in ignore_keys: del data[key]
            elif key in map_keys:
                data[map_keys[key]] = data[key]
                sanitize_json_dataset(data[key], ignore_keys, map_keys)
            else:
                sanitize_json_dataset(data[key], ignore_keys, map_keys)
    return data


nested, datatype1, datatype2 = False, "", ""


@logger
def New_Compare_Variables(step_data):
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
        Left = CommonUtil.compare_action_varnames["left"]; Right = CommonUtil.compare_action_varnames["right"]
        ignore_extra = True
        both_list = False
        match_by_index = False
        check_exclusion = False
        check_subset = False
        compare_json = False; ignore_keys = []; map_keys = {}
        # Whether to be case-sensitive or not when comparing strings. By setting
        # ignore_string_case=False, strings will be compared case-insensitively.
        ignore_string_case = False
        ignore_numeric_type_changes = False
        global nested, datatype1, datatype2
        nested, datatype1, datatype2 = False, "", ""

        # --- Deep-diff specific features, these default values are taken from the
        # deep diff docs.

        # truncate_datetime can take value one of 'second', 'minute', 'hour',
        # 'day' and truncate with this value datetime objects before hashing it
        truncate_datetime = None

        # Whether to be case-sensitive or not when comparing strings. By setting
        # ignore_string_case=False, strings will be compared case-insensitively.
        ignore_string_case = False

        # Whether to ignore float('nan') inequality in Python.
        ignore_nan_inequality = False

        # significant_digits defines the number of digits AFTER the decimal point
        # to be used in the comparison.
        significant_digits = None

        # math_epsilon uses Python's built in Math.isclose. It defines a tolerance
        # value which is passed to math.isclose(). Any numbers that are within the
        # tolerance will not report as being different. Any numbers outside of
        # that tolerance will show up as different.
        math_epsilon = None
        # --- Deep-diff end

        for left, mid, right in step_data:
            mid = mid.strip().lower()
            if mid in ("compare", "element parameter"):
                list1_name = left
                list2_name = right

            # Deep-diff specific features
            elif "diff: truncate datetime" in left:
                truncate_datetime = right.strip()
            elif "diff: ignore nan inequality" in left:
                ignore_nan_inequality = CommonUtil.parse_value_into_object(right) == True
            elif "diff: significant digits" in left:
                significant_digits = int(CommonUtil.parse_value_into_object(right))
            elif "diff: math epsilon" in left:
                math_epsilon = float(CommonUtil.parse_value_into_object(right))

            elif "action" in mid:
                action_type = right.replace(" ", "").replace("_", "").lower()
                if "exactmatch" in action_type:
                    match_by_index = True
                if "ignorelistorder" in action_type:
                    match_by_index = False
                # if action_type.startswith("ignore extra items"):  # Check exclusion is turned off. will turn on in future if needed
                #     check_exclusion = True
                if action_type == "subset":
                    check_subset = True
                if "json" in action_type:
                    compare_json = True
                if "ignorenumerictypechanges" in action_type:
                    ignore_numeric_type_changes = True
                if "ignorestringcase" in action_type:
                    ignore_string_case = True

            elif left.replace(" ", "").replace("_", "").lower() == "ignorekeys":
                ignore_keys = CommonUtil.parse_value_into_object(right.strip())
            elif left.replace(" ", "").replace("_", "").lower() == "mapkeys":
                map_keys = CommonUtil.parse_value_into_object(right.strip())
            elif mid.replace(" ", "").lower() == "label":
                Left = left.strip()
                Right = right.strip()

        if math_epsilon:
            match_by_index = False
            CommonUtil.ExecLog(sModuleInfo, f"Match By Index is set to False as Math Epsilon is being used", 2)

        list1 = CommonUtil.parse_value_into_object(list1_name)
        list2 = CommonUtil.parse_value_into_object(list2_name)

        try: list1_str = json.dumps(CommonUtil.parse_value_into_object(list1), indent=2, sort_keys=True)
        except: list1_str = str(list1)
        try: list2_str = json.dumps(CommonUtil.parse_value_into_object(list2), indent=2, sort_keys=True)
        except: list2_str = str(list2)

        datatype1 = get_datatype(list1)
        datatype2 = get_datatype(list2)

        if compare_json:
            # https://github.com/seperman/deepdiff
            # https://zepworks.com/deepdiff/6.2.3/diff.html
            temp_d = dict()
            for key in map_keys:
                temp_d[key] = map_keys[key]
                temp_d[map_keys[key]] = key
            map_keys = temp_d
            slist1 = sanitize_json_dataset(list1, ignore_keys, map_keys)
            slist2 = sanitize_json_dataset(list2, ignore_keys, map_keys)

            diff12 = DeepDiff(
                slist1,
                slist2,
                ignore_order=not match_by_index,
                ignore_string_case=ignore_string_case,
                ignore_numeric_type_changes=ignore_numeric_type_changes,

                truncate_datetime=truncate_datetime,
                ignore_nan_inequality=ignore_nan_inequality,
                significant_digits=significant_digits,
                math_epsilon=math_epsilon,
            )

            diff21 = DeepDiff(
                slist2,
                slist1,
                ignore_order=not match_by_index,
                ignore_string_case=ignore_string_case,
                ignore_numeric_type_changes=ignore_numeric_type_changes,

                truncate_datetime=truncate_datetime,
                ignore_nan_inequality=ignore_nan_inequality,
                significant_digits=significant_digits,
                math_epsilon=math_epsilon,
            )
            if not diff21 and not diff12:
                CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                CommonUtil.ExecLog(sModuleInfo, f"No difference found between {Left} and {Right}", 1)
                return "passed"
            else:
                CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                if diff21: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Left }:\n{pformat(diff21, indent=2)}", 3)
                if diff12: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Right}:\n{pformat(diff12, indent=2)}", 3)
                return "zeuz_failed"

        if check_subset:
            list1 = CommonUtil.parse_value_into_object(list1_name)
            list2 = CommonUtil.parse_value_into_object(list2_name)
            if type(list1) == str and type(list2) == str:
                if list1 == list2:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"{Right} str is equal to the {Left} str", 1)
                    return "passed"
                elif list1 in list2:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} str is a subset of {Right} str", 1)
                    return "passed"
                else:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} str is not a subset of {Right} str", 3)
                    return "zeuz_failed"

            if not (type(list1).__name__ in ("list", "tuple") and type(list2).__name__ in ("list", "tuple")):
                CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                CommonUtil.ExecLog(sModuleInfo, "To check subset both the variable should be list or tuple or str", 3)
                return "zeuz_failed"
            elif list1 == list2:
                CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                CommonUtil.ExecLog(sModuleInfo, f"{Right} list is equal to the {Left} list", 1)
                return "passed"
            elif all(x in list2 for x in list1):
                CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                CommonUtil.ExecLog(sModuleInfo, f"{Left} list is a subset of {Right} list", 1)
                return "passed"
            else:
                CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                CommonUtil.ExecLog(sModuleInfo, f"{Left} list is not a subset of {Right} list", 3)
                return "zeuz_failed"

        found_list = []
        not_found_list1 = []
        not_found_list2 = []

        if (isinstance(list1, list) or isinstance(list1, tuple)) and (isinstance(list2, list) or isinstance(list2, tuple)):
            both_list = True
            variable_list1 = list1
            variable_list2 = list2
            if (len(list1) and type(list1[0]).__name__ in ("list", "tuple")) or (len(list2) and type(list2[0]).__name__ in ("list", "tuple")):
                nested = True

            results = compare_list_tuple(list1, list2, check_exclusion, match_by_index)
            if check_exclusion:  # Check exclusion is turned off. will turn on in future if needed
                if nested and results == "not found":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"All items of {Right} list is not found in the {Left} list", 3)
                    return "zeuz_failed"
                elif nested and results == "all found":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"All items of {Right} list is found in the {Left} list", 1)
                    return "passed"
                elif isinstance(results, list):
                    found_list = results
                else:
                    print("invalid from check exclusion")
            elif not match_by_index:
                if nested and results == "not found":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    if _deep:
                        diff12 = DeepDiff(
                            list1,
                            list2,
                            ignore_order=not match_by_index,
                            ignore_string_case=not match_by_index,
                        )
                        diff21 = DeepDiff(
                            list2,
                            list1,
                            ignore_order=not match_by_index,
                            ignore_string_case=not match_by_index,
                        )
                        if diff21: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Left}:\n{pformat(diff21, indent=2)}", 3)
                        if diff12: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Right}:\n{pformat(diff12, indent=2)}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"All items of {Left} list and {Right} list did not match", 3)
                    return "zeuz_failed"
                elif nested and results == "all found":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"All items of {Left} list and {Right} list matched", 1)
                    return "passed"
                elif nested and results == "2nd list larger":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"Somewhere inside {Right} list has more items than {Left} list", 3)
                    return "zeuz_failed"
                elif nested and results == "1st list larger":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"Somewhere inside {Left} list has more items than {Right} list", 3)
                    return "zeuz_failed"
                elif isinstance(results, tuple):
                    found_list, not_found_list1, not_found_list2 = results
                else:
                    print("invalid from not match by index")
            else:
                if results == "not matched":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    if _deep:
                        diff12 = DeepDiff(
                            list1,
                            list2,
                            ignore_order=not match_by_index,
                            ignore_string_case=not match_by_index,
                        )
                        diff21 = DeepDiff(
                            list2,
                            list1,
                            ignore_order=not match_by_index,
                            ignore_string_case=not match_by_index,
                        )
                        from pprint import pprint
                        if diff21: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Left}:\n{pformat(diff21, indent=2)}", 3)
                        if diff12: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Right}:\n{pformat(diff12, indent=2)}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} list and {Right} list did not match", 3)
                    return "zeuz_failed"
                elif results == "all matched":
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"All items of {Left} list and {Right} list did matched", 1)
                    return "passed"
                elif isinstance(results, tuple):
                    found_list, not_found_list1, not_found_list2, pass_count, fail_count = results
        elif isinstance(list1, dict) and isinstance(list2, dict):  # if both are dict
            for key in list1:
                if key in list2:
                    if key not in taken:
                        new_tuple = (key, list1[key])
                        variable_list1.append(new_tuple)
                        new_tuple = (key, list2[key])
                        variable_list2.append(new_tuple)
                        taken.append(key)
                        if str(list1[key]).lower().strip() == str(list2[key]).lower().strip():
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
                        if str(list1[key]).lower().strip() == str(list2[key]).lower().strip():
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
        else:
            if not match_by_index:
                if str(list1) == str(list2):
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} and {Right} value matched", 1)
                    return "passed"
                else:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} and {Right} value did not match", 3)
                    return "zeuz_failed"
            else:
                if list1 == list2:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} and {Right} value matched", 1)
                    return "passed"
                else:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} and {Right} value did not match", 3)
                    return "zeuz_failed"
        """ Below code is useless now"""
        if nested:
            pass
        else:
            if check_exclusion: # Check exclusion is turned off. will turn on in future if needed
                if len(found_list) > 0:
                    CommonUtil.ExecLog(
                        sModuleInfo, "Match found for items: %s" % found_list, 3
                    )
                    return "zeuz_failed"
                else:
                    CommonUtil.ExecLog(sModuleInfo, "No match found", 1)
                    return "passed"
            try: list1_str = json.dumps(CommonUtil.parse_value_into_object(list1), indent=2, sort_keys=True)
            except: list1_str = str(list1)
            try: list2_str = json.dumps(CommonUtil.parse_value_into_object(list2), indent=2, sort_keys=True)
            except: list2_str = str(list2)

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
                    if match_by_index:
                        if list1 == list2:
                            CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 1)
                            CommonUtil.ExecLog(sModuleInfo, f"{Left} and {Right} value matched", 1)
                            return "passed"
                        else:
                            CommonUtil.ExecLog(sModuleInfo, f"{Left} ({datatype1}):\n{list1_str}\n\n{Right} ({datatype2}):\n{list2_str}", 3)
                            CommonUtil.ExecLog(sModuleInfo, f"{Left} and {Right} value did not match", 3)
                            return "zeuz_failed"
                    else:
                        CommonUtil.ExecLog(sModuleInfo, "Right now we only support 'exact match' for dictionary comparison", 3)
                        return "zeuz_failed"


            else:
                if len(not_found_list1) > 0 or len(not_found_list2) > 0:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} (Simple list):\n{list1_str}\n\n{Right} (Simple list):\n{list2_str}", 3)
                    if _deep:
                        diff12 = DeepDiff(
                            list1,
                            list2,
                            ignore_order=not match_by_index,
                            ignore_string_case=not match_by_index,
                        )
                        diff21 = DeepDiff(
                            list2,
                            list1,
                            ignore_order=not match_by_index,
                            ignore_string_case=not match_by_index,
                        )
                        if diff21: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Left}:\n{pformat(diff21, indent=2)}", 3)
                        if diff12: CommonUtil.ExecLog(sModuleInfo, f"Difference found in {Right}:\n{pformat(diff12, indent=2)}", 3)
                    return "zeuz_failed"
                else:
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} (Simple list):\n{list1_str}\n\n{Right} (Simple list):\n{list2_str}", 1)
                    CommonUtil.ExecLog(sModuleInfo, f"{Left} list and {Right} list matched.", 1)
                    return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def compare_list_tuple(list1, list2, check_exclusion, match_by_index):
    found_list, not_found_list1, not_found_list2, pass_count, fail_count = [], [], [], 0, 0
    global nested
    if check_exclusion: # Check exclusion is turned off. will turn on in future if needed
        if nested and len(list1) != len(list2):
            pass
        for each2 in list2:
            if isinstance(each2, list) or isinstance(each2, tuple):
                nested = True
                for each1 in list1:
                    found_status = compare_list_tuple(each1, each2, check_exclusion, match_by_index)
                    if found_status == "not found":
                        return "not found"
                    elif found_status == "all found":
                        return "all found"
            elif nested and each2 not in list1:
                return "not found"
            elif not nested and each2 in list1:
                found_list.append(each2)
        if nested:
            return "all found"
        else:
            return found_list

    elif not match_by_index:
        '''Matching list length causes many edge case failure. So removing it'''
        # if nested and len(list1) != len(list2):
        #     if len(list2) > len(list1):
        #         return "2nd list larger"
        #     elif len(list1) > len(list2):
        #         return "1st list larger"
        for each1 in list1:
            if isinstance(each1, list) or isinstance(each1, tuple):
                nested = True
                for each2 in list2:
                    found_status = compare_list_tuple(each1, each2, check_exclusion, match_by_index)
                    if found_status == "not found":
                        continue
                    if found_status == "all found":
                        # return "all found"
                        break
                    # if found_status == "2nd list larger":
                    #     return "2nd list larger"
                    # if found_status == "1st list larger":
                    #     return "1st list larger"
                else:
                    return "not found"
            elif nested and str(each1).strip().lower() not in [str(i).strip().lower() for i in list2]:
                return "not found"
            elif not nested and str(each1).strip().lower() in [str(i).strip().lower() for i in list2]:
                found_list.append(each1)
                pass_count += 1
            elif not nested:
                not_found_list1.append(each1)
                fail_count += 1
        for each2 in list2:
            if isinstance(each2, list) or isinstance(each2, tuple):
                nested = True
                for each1 in list1:
                    found_status = compare_list_tuple(each2, each1, check_exclusion, match_by_index)
                    if found_status == "not found":
                        continue
                    if found_status == "all found":
                        # return "all found"
                        break
                    # if found_status == "2nd list larger":
                    #     return "2nd list larger"
                    # if found_status == "1st list larger":
                    #     return "1st list larger"
                else:
                    return "not found"
            elif nested and str(each2).strip().lower() not in [str(i).strip().lower() for i in list1]:
                return "not found"
            elif not nested and str(each2).strip().lower() not in [str(i).strip().lower() for i in list1]:
                not_found_list2.append(each2)
        if nested:
            return "all found"
        else:
            return found_list, not_found_list1, not_found_list2

    else:
        if (len(list1) and type(list1[0]).__name__ in ("list", "tuple")) or (len(list2) and type(list2[0]).__name__ in ("list", "tuple")):
            nested = True  # Maybe its not needed here in exact match
        if type(list1).__name__ in ("list", "tuple"):
            list1 = get_list(list1)
        if type(list2).__name__ in ("list", "tuple"):
            list2 = get_list(list2)
        if list1 == list2:
            return "all matched"
        else:
            return "not matched"

        """ Old method removed """
        # for cnt in range(len(list1)):
        #     if list1[cnt] == list2[cnt]:
        #         found_list.append(list1[cnt])
        #         pass_count += 1
        #     else:
        #         not_found_list2.append(list1[cnt])
        #         not_found_list1.append(list2[cnt])
        #         fail_count += 1
        # return found_list, not_found_list1, not_found_list2, pass_count, fail_count


def get_list(value):
    if isinstance(value, tuple) or isinstance(value, list):
        for cnt in range(len(value)):
            if isinstance(value[cnt], tuple) or isinstance(value[cnt], list):
                value[cnt] = get_list(value[cnt])
            if isinstance(value[cnt], tuple):
                value[cnt] = list(value[cnt])
    return value


def get_datatype(value):
    datatype = ""
    each = type(value).__name__
    if each not in ("list", "tuple"):
        return each
    while True:
        each = type(value).__name__
        if each in ("list", "tuple"):
            datatype += each + " of "
            try: value = value[0]
            except: return datatype[:-4]
        else:
            return datatype[:-4]



@logger
@deprecated
def Save_Variable(data_set):
    """ Assign a value to a variable stored in shared variables """
    variable_name = ""
    variable_value = ""
    for each in data_set:
        if each[1] == "element parameter" or "optional parameter" in each[1]:
            variable_name = each[0]
            variable_value = each[2]
    if variable_name != "" and variable_value != "":
        return sr.Set_Shared_Variables(variable_name, variable_value)
    else:
        return "zeuz_failed"


@logger
def save_length(data_set):
    """Save the length/size of a given value into a variable."""

    variable_name = ""
    value = ""
    for each in data_set:
        if "optional parameter" in each[1]:
            variable_name = each[0]
            value = each[2]

    value = CommonUtil.parse_value_into_object(value)

    try:
        value_length = len(value)
        return sr.Set_Shared_Variables(variable_name, value_length)
    except:
        return "zeuz_failed"


@logger
def Save_Current_Time(data_set):
    """ Assign a value to a variable stored in shared variables """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    variable_name = ""
    variable_value = ""
    time = ""
    now_hour = 0.00
    now = datetime.datetime.now()
    for each in data_set:
        if each[1] == "element parameter":
            variable_name = each[0]
            if now.hour >= 12:
                time = "PM"
            else:
                time = "AM"

            if now.hour > 12:
                now_hour = now.hour - 12
            else:
                now_hour = now.hour

            variable_value = (
                str(months[now.month])
                + " "
                + str(now.day)
                + ", "
                + str(now.year)
                + ", "
                + str(now_hour)
                + ":"
                + str(now.minute)
                + " "
                + time
            )
            print(variable_value)
    if variable_name != "" and variable_value != "":
        return sr.Set_Shared_Variables(variable_name, variable_value)
    else:
        return "zeuz_failed"


@logger
def delete_all_shared_variables(data_set):
    """ Delete all shared variables - Wrapper for Clean_Up_Shared_Variables() """
    # To delete only one, use the action "save variable", and set it to an empty string
    # Takes no inputs

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        return sr.Clean_Up_Shared_Variables(sr.Get_Shared_Variables("run_id"))
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
@deprecated
def append_list_shared_variable(data_set):
    """ Creates and appends a python list variable """
    # Note: List is created if it doesn't already exist

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Parse data set
        tmp = data_set[0][
            2
        ].strip()  # Get key and value from Value field and clean them
        shared_var = tmp.split("=")[0].strip()  # Get variable name
        tmp = tmp.replace(shared_var, "").strip().replace("=", "", 1)

        separator = ","
        if "|,|" in tmp:
            separator = "|,|"
        values = tmp.split(separator)  # Get values (could be several)

        # Append all values
        for value in values:
            result = sr.Append_List_Shared_Variables(shared_var, value.strip())
        return result
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
@deprecated
def append_dict_shared_variable(data_set):
    """ Creates and appends a python dict variable """
    # Note: List is created if it doesn't already exist

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Parse data set
        tmp = data_set[0][
            2
        ].strip()  # Get key and value from Value field and clean them
        shared_var = tmp.split("=")[0].strip()  # Get variable name
        tmp = tmp.replace(shared_var, "").strip().replace("=", "", 1)
        values = tmp.split(",")  # Get values (could be several)

        # Append all values
        for value in values:
            k = ""
            v = ""
            separator = ":"
            if "|:|" in value:
                separator = "|:|"
            value = str(value).split(separator)
            k = str(value[0]).strip()
            v = str(value[1]).strip()
            value = collections.OrderedDict()
            value[k] = v
            result = sr.Append_Dict_Shared_Variables(shared_var, value)
        return result
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())

@deprecated
@logger
def save_dict_value_by_key(data_set):
    """ Gets the value of a key in a dictionary and saves it in a shared variable """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(
        sModuleInfo,
        "You can access any index of list or dictionary using python syntax.\n" +
        " Use our other action 'Save variable - number string list dictionary'",
        2)
    try:
        # Split the data into left and right side (just like variable assignment x = y)
        left_side, right_side = data_set[0][2].split("=", 1)

        # Name of the shared variable where the value will be stored
        variable_name = left_side.strip()

        # Split the dictionary and the key
        _dict, _key = right_side.strip().rsplit("|", 1)

        # Strip any unnecessary white spaces
        _dict = _dict.strip()
        _key = _key.strip()

        # Convert _dict string into an actual dictionary
        # https://stackoverflow.com/a/21154138/1941132
        _dict = ast.literal_eval(_dict)

        # Find the value of the key present in the dictionary
        variable_value = _dict[_key]

        # Store it into shared variables
        return sr.Set_Shared_Variables(variable_name, variable_value)
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def save_key_value_from_dict_list(data_set):
    """
    From a list of dictionaries, return the value of another key in the dictionary
    that matches the given key value pair

    my_val = %|my_dict|% | %|key_to_match|% |equals| %|value_to_match|% | %|key_to_return|%
    my_val = my_dict | key_to_match == value_to_match | key_to_return
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Split the data into left and right side (just like variable assignment x = y)
        left_side, right_side = data_set[0][2].split("=", 1)

        # Name of the shared variable where the value will be stored
        variable_name = left_side.strip()

        # Split the list of dictionary and the key-value pair
        list_of_dict, key_and_val, key_to_return = right_side.strip().split("|", 2)

        # Split the key value pair
        key_to_match, val_to_match = key_and_val.split("==", 1)

        # Strip any unnecessary white spaces
        list_of_dict = list_of_dict.strip()
        key_to_match = key_to_match.strip()
        val_to_match = val_to_match.strip()
        key_to_return = key_to_return.strip()

        # Convert list_of_dict string into an actual list
        # https://stackoverflow.com/a/21154138/1941132
        list_of_dict = ast.literal_eval(list_of_dict)

        variable_value = None

        for each in list_of_dict:
            if (
                key_to_match in each
                and each[key_to_match] == val_to_match
                and key_to_return in each
            ):
                variable_value = each[key_to_return]
                break

        if variable_value:
            # Store it into shared variables
            return sr.Set_Shared_Variables(variable_name, variable_value)
        else:
            return "zeuz_failed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def extract_date(data_set):
    """
    Parse date from a given string and save it into a variable

    Action format:
    parse date          common action           variable_name = %|string_containing_date|%
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        variable_name = None
        variable_value = None
        date_format = None

        for row in data_set:
            if "action" in row[1]:
                # Split the data into left and right side (just like variable assignment x = y)
                variable_name, str_containing_date = data_set[0][2].split("=", 1)

                # Strip any unnecessary white spaces
                variable_name = variable_name.strip()
                str_containing_date = str_containing_date.strip()

                # Extract the date and convert it into datetime object
                extracted_date = datefinder.find_dates(str_containing_date).__next__()
            elif "optional parameter" in row[1]:
                date_format = row[2]

        if not date_format:
            variable_value = str(extracted_date)
        else:
            variable_value = extracted_date.strftime(date_format)

        # Store it into shared variables
        return sr.Set_Shared_Variables(variable_name, variable_value)
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
@deprecated
def insert_list_into_another_list(data_set):
    """ Creates and appends a python list variable """
    # Note: List is created if it doesn't already exist

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Parse data set
        tmp = data_set[0][
            2
        ].strip()  # Get key and value from Value field and clean them
        tmp = tmp.split("=",1)  # Get variable name
        parent_list_name = tmp[0].strip()
        if ";" in str(tmp[1]):  # direct initialization parent_list = [[a,b,c],[x,y,z]]
            parent_separator = ";"
            if "|;|" in str(tmp[1]):
                parent_separator = "|;|"
            parent_list_splitted_by_semicolon = (
                str(tmp[1]).strip().split(parent_separator)
            )
            for each_split in parent_list_splitted_by_semicolon:
                separator = ","
                if "|,|" in each_split:
                    separator = "|,|"
                child_list_raw = each_split.strip().split(separator)
                child_list = []
                for element in child_list_raw:
                    child_list.append(element.strip())
                result = sr.Append_List_Shared_Variables(
                    parent_list_name, child_list, value_as_list=True
                )
                if result in failed_tag_list:
                    return result
        else:  # normal insert parent_list = [list1,list2]
            separator = ","
            if "|,|" in str(tmp[1]):
                separator = "|,|"
            all_child_list_names = str(tmp[1]).strip().split(separator)

            for child_list_name in all_child_list_names:
                if not sr.Test_Shared_Variables(child_list_name):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "List named %s not found in shared variables" % child_list_name,
                        3,
                    )
                    return "zeuz_failed"
                child_list = sr.Get_Shared_Variables(child_list_name)
                # Append all values
                result = sr.Append_List_Shared_Variables(
                    parent_list_name, child_list, value_as_list=True
                )
                if result in failed_tag_list:
                    return result
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
@deprecated
def insert_dict_into_another_dict(data_set):
    """ Creates and appends a python list variable """
    # Note: List is created if it doesn't already exist

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Parse data set
        tmp = (
            data_set[0][2].replace(" ", "").strip()
        )  # Get key and value from Value field and clean them
        tmp = tmp.split("=")  # Get variable name
        parent_dict_name = tmp[0].strip()
        separator = ","
        if "|,|" in str(tmp[1]):
            separator = "|,|"
        all_child_dict_names = tmp[1].strip().split(separator)

        for child_dict_name in all_child_dict_names:
            separator = ":"
            if "|:|" in str(child_dict_name):
                separator = "|:|"
            splitted_text = str(child_dict_name).split(separator)
            key = str(splitted_text[0]).strip()
            dict_name = str(splitted_text[1]).strip()

            if not sr.Test_Shared_Variables(dict_name):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Dict named %s not found in shared variables" % dict_name,
                    3,
                )
                return "zeuz_failed"
            child_dict = sr.Get_Shared_Variables(dict_name)
            # Append all values
            result = sr.Append_Dict_Shared_Variables(
                key, child_dict, parent_dict=parent_dict_name
            )
            if result in failed_tag_list:
                return result
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def sequential_actions_settings(data_set):
    """ Test Step front end for modifying certain variables used by Sequential Actions """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Parse data set
        tmp = (
            data_set[0][2].replace(" ", "").strip()
        )  # Get key and value from Value field and clean them
        shared_var = tmp.split("=")[0].strip().lower()  # Retrieve variable name
        value = tmp.replace(shared_var + "=", "").strip()  # Retrieve value for variable

        # Verify this is a real variable (should be set somewhere else)
        if not sr.Test_Shared_Variables(shared_var):
            CommonUtil.ExecLog(
                sModuleInfo,
                "The variable name specified (%s) is not a valid Sequential Action variable"
                % str(shared_var),
                3,
            )
            return "zeuz_failed"

        # Save variable - all functions that use this variable will now use the new value
        CommonUtil.ExecLog(
            sModuleInfo,
            "Changing Sequential Action setting of %s from %s to %s"
            % (str(shared_var), str(sr.Get_Shared_Variables(shared_var)), str(value)),
            1,
        )
        return sr.Set_Shared_Variables(shared_var, value)
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def print_shared_variables():
    for each in sr.shared_variables:
        print(each + " : " + str(sr.shared_variables[each]))


@logger
def set_server_variable(data_set):
    # can set multiple server variable with one action
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        run_id = sr.Get_Shared_Variables("run_id")

        for row in data_set:
            if (
                str(row[1]).strip().lower() == "element parameter"
                or "optional parameter" in str(row[1]).strip().lower()
            ):
                key = str(row[0]).strip()
                value = str(row[2]).strip()
                # call main driver to send var to server
                MainDriverApi.set_server_variable(run_id, key, value)

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def get_server_variable(data_set):
    # can get multiple server variable with one action
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        run_id = sr.Get_Shared_Variables("run_id")

        for row in data_set:
            if (
                str(row[1]).strip().lower() == "element parameter"
                or "optional parameter" in str(row[1]).strip().lower()
            ):
                key = str(row[0]).strip()

                dict = MainDriverApi.get_server_variable(run_id, key)
                for key in dict:
                    sr.Set_Shared_Variables(key, dict[key])
                    CommonUtil.ExecLog(
                        sModuleInfo, "Got server variable %s='%s'" % (key, dict[key]), 1
                    )

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def get_server_variable_and_wait(data_set):
    # can get multiple server variable with one action
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        run_id = sr.Get_Shared_Variables("run_id")

        key = ""
        wait_time = 5
        for row in data_set:
            if (
                str(row[1]).strip().lower() == "element parameter"
                or "optional parameter" in str(row[1]).strip().lower()
            ):
                key = str(row[0]).strip()
            if str(row[1]).strip().lower() == "action":
                wait_time = int(str(row[2]).strip())

        i = 1
        dict = {}
        CommonUtil.ExecLog(sModuleInfo, "Waiting for server variable '%s'" % key, 1)
        while i <= wait_time:
            dict = MainDriverApi.get_all_server_variable(run_id)
            try:
                if key in dict and dict[key] != "null":
                    break
                elif (
                    "is_failed" in dict
                    and dict["is_failed"] != "null"
                    and dict["is_failed"] == "yes"
                ):
                    failed_machine = ""
                    if "failed_machine" in dict:
                        failed_machine = dict["failed_machine"]
                    if (
                        failed_machine
                        == (CommonUtil.MachineInfo().getLocalUser()).lower()
                    ):
                        continue

                    MainDriverApi.failed_due_to_linked_fail = True
                    failed_test_case = ""
                    if "failed_test_case" in dict:
                        failed_test_case = dict["failed_test_case"]

                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Linked test case '%s' failed in machine '%s'.. Test Case Failed..."
                        % (failed_test_case, failed_machine),
                        3,
                    )
                    return "zeuz_failed"
                else:
                    time.sleep(1)
            except:
                pass
            i += 1

        if key in dict and dict[key] != "null":
            sr.Set_Shared_Variables(key, dict[key])
            CommonUtil.ExecLog(
                sModuleInfo, "Got server variable %s='%s'" % (key, dict[key]), 1
            )
        else:
            CommonUtil.ExecLog(
                sModuleInfo, "Couldn't get server variable %s again" % (key), 3
            )
            return "zeuz_failed"

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def get_all_server_variable(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        run_id = sr.Get_Shared_Variables("run_id")

        dict = MainDriverApi.get_all_server_variable(run_id)
        for key in dict:
            sr.Set_Shared_Variables(key, dict[key])
            CommonUtil.ExecLog(
                sModuleInfo, "Got server variable %s='%s'" % (key, dict[key]), 1
            )
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def start_timer(data_set):
    """ Test Step front end for modifying certain variables used by Sequential Actions """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Parse data set
        try:
            seconds = int(str(data_set[0][2]).strip())  # Get no. of seconds for timer
        except:
            seconds = 0

        CommonUtil.ExecLog(sModuleInfo, "Starting timer", 1)

        if seconds >= 0:
            return sr.Set_Shared_Variables(
                "timer", datetime.datetime.now() - timedelta(seconds=seconds)
            )
        else:
            return sr.Set_Shared_Variables(
                "timer", datetime.datetime.now() + timedelta(seconds=abs(seconds))
            )
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def wait_for_timer(data_set):
    """ Test Step front end for modifying certain variables used by Sequential Actions """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        seconds_to_wait = int(str(data_set[0][2]).strip())
        # Parse data set
        start_time = sr.Get_Shared_Variables("timer")
        if start_time in failed_tag_list:
            CommonUtil.ExecLog(
                sModuleInfo, "Timer wasn't started, please start timer first", 3
            )

        delta = datetime.datetime.now() - start_time
        delta = int(delta.total_seconds())

        if delta > seconds_to_wait:
            CommonUtil.ExecLog(
                sModuleInfo, "Timer have expired before the execution was completed", 3
            )
            return "zeuz_failed"

        sleep_time = seconds_to_wait - delta
        CommonUtil.ExecLog(
            sModuleInfo, "%d seconds remaining for timer" % sleep_time, 1
        )
        CommonUtil.ExecLog(sModuleInfo, "Will wait for %d seconds" % sleep_time, 1)
        time.sleep(sleep_time)

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
@deprecated
def create_3d_list(data_set):
    """ Creates and appends a python list variable """
    # Note: List is created if it doesn't already exist

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # Parse data set
        tmp = data_set[0][
            2
        ].strip()  # Get key and value from Value field and clean them
        tmp = tmp.split("=",1)  # Get variable name
        parent_list_name = tmp[0].strip()
        if ";;" in str(tmp[1]):
            major_parent_separator = ";;"
            if "|;;|" in str(tmp[1]):
                major_parent_separator = "|;;|"
            a_3d_list_splitted_by_semicolon = (
                str(tmp[1]).strip().split(major_parent_separator)
            )
            for each_2d_list in a_3d_list_splitted_by_semicolon:
                a_2d_list = []
                if ";" in str(
                    each_2d_list
                ):  # direct initialization parent_list = [[a,b,c],[x,y,z]]
                    parent_separator = ";"
                    if "|;|" in str(each_2d_list):
                        parent_separator = "|;|"
                    parent_list_splitted_by_semicolon = (
                        str(each_2d_list).strip().split(parent_separator)
                    )
                    for each_split in parent_list_splitted_by_semicolon:
                        separator = ","
                        if "|,|" in each_split:
                            separator = "|,|"
                        child_list_raw = each_split.strip().split(separator)
                        child_list = []
                        for element in child_list_raw:
                            child_list.append(element.strip())
                        a_2d_list.append(child_list)
                else:
                    separator = ","
                    if "|,|" in each_2d_list:
                        separator = "|,|"
                    child_list_raw = each_2d_list.strip().split(separator)
                    child_list = []
                    for element in child_list_raw:
                        child_list.append(element.strip())
                    a_2d_list.append(child_list)
                result = sr.Append_List_Shared_Variables(
                    parent_list_name, a_2d_list, value_as_list=True
                )
                if result in failed_tag_list:
                    return result
        else:
            a_2d_list = []
            if ";" in str(
                tmp[1]
            ):  # direct initialization parent_list = [[a,b,c],[x,y,z]]
                parent_separator = ";"
                if "|;|" in str(tmp[1]):
                    parent_separator = "|;|"
                parent_list_splitted_by_semicolon = (
                    str(tmp[1]).strip().split(parent_separator)
                )
                for each_split in parent_list_splitted_by_semicolon:
                    separator = ","
                    if "|,|" in each_split:
                        separator = "|,|"
                    child_list_raw = each_split.strip().split(separator)
                    child_list = []
                    for element in child_list_raw:
                        child_list.append(element.strip())
                    a_2d_list.append(child_list)
            else:
                separator = ","
                if "|,|" in str(tmp[1]):
                    separator = "|,|"
                child_list_raw = str(tmp[1]).strip().split(separator)
                child_list = []
                for element in child_list_raw:
                    child_list.append(element.strip())
                a_2d_list.append(child_list)
            result = sr.Append_List_Shared_Variables(
                parent_list_name, a_2d_list, value_as_list=True
            )
            if result in failed_tag_list:
                return result

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def download_ftp_file(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        ftp_srv = ""
        ftp_usr = ""
        ftp_pass = ""
        file_to_download = ""
        local_file_path = ""

        for row in data_set:
            if str(row[0]).strip().lower() == "ftp server":
                ftp_srv = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "ftp user":
                ftp_usr = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "ftp password":
                ftp_pass = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "file to download":
                file_to_download = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "local file path":
                local_file_path = str(row[2]).strip()
                local_file_path = CommonUtil.path_parser(local_file_path)

        if ftp_usr == "" or ftp_srv == "" or ftp_pass == "" or file_to_download == "":
            CommonUtil.ExecLog(
                sModuleInfo,
                "FTP server info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        if local_file_path == "":
            local_file_path = FileUtilities.get_home_folder()
            file_name = file_to_download.split("/")[-1:][0]
            local_file_path = local_file_path + os.sep + file_name
            CommonUtil.ExecLog(
                sModuleInfo,
                "Local file path not given, downloading the ftp file in the root directory path '%s'"
                % str(local_file_path),
                2,
            )
        elif "/" not in local_file_path and "\\" not in local_file_path:
            local_file_path = FileUtilities.get_home_folder() + os.sep + local_file_path
            CommonUtil.ExecLog(
                sModuleInfo,
                "Local file path not given, downloading the ftp file in the root directory path '%s'"
                % str(local_file_path),
                2,
            )

        ftp = ftplib.FTP(ftp_srv)
        ftp.login(ftp_usr, ftp_pass)

        files = [(file_to_download, local_file_path)]

        for file_ in files:
            with open(file_[1], "wb") as f:
                ftp.retrbinary("RETR " + file_[0], f.write)
        ftp.quit()

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def send_mail(data_set):
    """
    This is the action to send a mail

    Example:
    Field	            Sub Field	            Value
    smtp server         element parameter	    smtp.gmail.com
    smtp port           element parameter       587
    sender email        element parameter       sender@gmail.com
    sender password     element parameter       sender_pass
    receiver email      element parameter       receiver@gmail.com
    subject             element parameter       mail_subject
    body                element parameter       main content
    send mail           common action           send mail
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        smtp_server = ""
        smtp_port = ""
        sender_email = ""
        sender_password = ""
        receiver_email = ""
        subject = ""
        body = ""

        for row in data_set:
            if str(row[0]).strip().lower() == "smtp server":
                smtp_server = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "smtp port":
                smtp_port = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "sender email":
                sender_email = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "sender password":
                sender_password = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "receiver email":
                receiver_email = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "subject":
                subject = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "body":
                body = str(row[2]).strip()

        if (
            smtp_server == ""
            or smtp_port == ""
            or sender_email == ""
            or sender_password == ""
        ):
            CommonUtil.ExecLog(
                sModuleInfo,
                "SMTP server info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        # Function to send email
        send_email(
            smtp_server,
            smtp_port,
            sender_email,
            sender_password,
            receiver_email,
            subject,
            body,
        )

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def check_latest_mail(data_set):
    """
    This is the action to check sender's name, mail and subject of the latest mail

    Example:
    Field	                Sub Field	            Value
    imap host               element parameter	    imap.gmail.com
    imap port               element parameter       993
    imap user               element parameter       user@gmail.com
    imap password           element parameter       user_pass
    select mailbox          element parameter       INBOX
    subject to check        element parameter       mail_subject
    sender mail to check    element parameter       sender@gmail.com
    sender name to check    optional parameter      Sender Name
    check latest mail       common action           check latest mail
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        imap_host = ""
        imap_port = ""
        imap_user = ""
        imap_pass = ""
        select_mailbox = ""
        subject_to_check = ""
        sender_mail_to_check = ""
        sender_name_to_check = ""

        for left, mid, right in data_set:
            left = left.lower()
            right = right.strip()
            if "imap host" in left:
                imap_host = right
            elif "imap port" in left:
                imap_port = right
            elif  "imap user" in left:
                imap_user = right
            elif "imap password" in left:
                imap_pass = right
            elif "select mailbox" in left:
                select_mailbox = right
            elif "subject to check" in left:
                subject_to_check = right
            elif "sender mail to check" in left:
                sender_mail_to_check = right
            elif "sender name to check" in left:
                sender_name_to_check = right


        if imap_host == "" or imap_port == "" or imap_user == "" or imap_pass == "":
            CommonUtil.ExecLog(
                sModuleInfo,
                "please provide the imap credentials for your mail server, see action help",
                3,
            )
            return "zeuz_failed"
        if not subject_to_check and not sender_mail_to_check and not sender_name_to_check:
            CommonUtil.ExecLog(
                sModuleInfo,
                "One of the following 3 parameters is required: subject, sender name, email body",
                3,
            )
            return "zeuz_failed"
        # Function to send email
        result = check_latest_received_email(
            imap_host,
            imap_port,
            imap_user,
            imap_pass,
            select_mailbox,
            subject_to_check,
            sender_mail_to_check,
            sender_name_to_check
        )

        if result:
            CommonUtil.ExecLog(sModuleInfo, "Email parameters matched", 1)
            return "passed"
        else:
            CommonUtil.ExecLog(sModuleInfo, "Email parameters didn't match", 3)
            return "zeuz_failed"
            return "zeuz_failed"

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def validate_schema(data_set):
    """Validates a given JSON/Python object against a given JSON schema."""

    from jsonschema import validate, draft7_format_checker

    try:
        schema = None
        data = None
        variable_name = None

        for left, mid, right in data_set:
            if "action" in mid:
                variable_name = right.strip()
            elif "schema" in left:
                schema = right.strip()
            elif "data" in left:
                data = right.strip()

        try:
            data = CommonUtil.parse_value_into_object(data)
            schema = CommonUtil.parse_value_into_object(schema)

            validate(
                instance=data,
                schema=schema,
                format_checker=draft7_format_checker,
            )
        except Exception as e:
            sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
            CommonUtil.ExecLog(
                sModuleInfo,
                "Schema validation failed.\n%s" % e,
                3,
            )
            return CommonUtil.Exception_Handler(sys.exc_info())

        sr.Set_Shared_Variables(variable_name, True, print_variable=True)
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())

@deprecated
@logger
def write_into_single_cell_in_excel(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Try our new action named 'Write into excel'", 2)
    try:
        sheet_name = ""
        column = ""
        column_number = ""
        value = ""
        excel_file_path = ""

        for left, mid, right in data_set:
            left = left.lower()
            right = right.strip()
            if "sheet name" in left:
                sheet_name = right
            elif "column name" in left:
                column = right
            elif "column number" in left:
                column_number = right
            elif "text to write" in left:
                value = right
            elif "excel file path" in left:
                filepath = right.strip()
                excel_file_path = Path(CommonUtil.path_parser(filepath))

        if (
            sheet_name == ""
            or column == ""
            or column_number == ""
            or excel_file_path == ""
        ):
            CommonUtil.ExecLog(
                sModuleInfo,
                "Excel file info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        wb = xw.Book(excel_file_path)
        sheet = wb.sheets[sheet_name]
        cell_value = "%s%s" % (column, column_number)
        sheet.range(cell_value).value = value
        wb.save(excel_file_path)

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def excel_write(data_set):
    """
    Action to write data into Excel file. To write hundreds of rows and column only one action is enough

    Example 1:
    Field	            Sub Field	        Value
    file path           element parameter	F:\Automation Solutionz\a.xlsx
    sheet name          element parameter	Sheet1
    starting cell       element parameter	E2
    expand              optional parameter	right
    write into excel    common action   	["Expand to right",1.1021,"10.101"]

    Example 2:
    Field	            Sub Field	        Value
    file path           element parameter	F:\Automation Solutionz\a.xlsx
    sheet name          element parameter	Sheet1
    starting cell       element parameter	E4
    expand              optional parameter	down
    write into excel    common action   	["Exapand down",1.10,"10.01"]

    Example 3:
    Field	            Sub Field	        Value
    file path           element parameter	F:\Automation Solutionz\a.xlsx
    sheet name          element parameter	Sheet1
    starting cell       element parameter	F9
    write into excel    common action   	Hello world

    Example 4:
    Field	            Sub Field	        Value
    file path           element parameter	F:\Automation Solutionz\a.xlsx
    sheet name          element parameter	Sheet1
    starting cell       element parameter	F13
    write into excel    common action   	[["Name","Dept","Salary"],["Mike","Marketing","1050.55 dollar"],
                                            ["Fred","Sales",1040],["John","Developer",1040.55]]

    Example 5:
    Field	            Sub Field	        Value
    file path           element parameter	F:\Automation Solutionz\a.xlsx
    sheet name          element parameter	Sheet1
    starting cell       element parameter	F9
    write into excel    common action   	%|Excel_variable|%
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        module_name = "xlwings"
        sheet_name = ""
        cell = ""
        expand = "right"
        value = ""
        excel_file_path = ""
        rename = ""

        for left, mid, right in data_set:
            left = left.lower()
            right = right.strip()
            if "module" in left:
                module_name = right.strip().lower()
            elif "sheet name" in left:
                sheet_name = right.strip()
            elif "rename sheet" in left:
                rename = right.strip()
            elif "starting cell" in left:
                cell = right.strip()
            elif "expand" in left:
                expand = right.strip().lower()
            elif "write into excel" in left:
                value = CommonUtil.parse_value_into_object(right)
            elif "file path" in left:
                filepath = right.strip()
                excel_file_path = Path(CommonUtil.path_parser(filepath))

        if (
            sheet_name == ""
            or cell == ""
            or excel_file_path == ""
        ):
            CommonUtil.ExecLog(
                sModuleInfo,
                "Excel file info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        if module_name == "openpyxl":
            # excel_write_openpyxl(excel_file_path, sheet_name, cell, value, expand, rename)
            from openpyxl import Workbook, load_workbook
            from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
            import os.path

            # Check if the filepath exist. If not, the create the excel file in that path
            if not os.path.isfile(excel_file_path):
                wb = Workbook()
                # wb.save(excel_file_path)
                sheet = wb.active
                sheet.title = sheet_name
                # wb.save(excel_file_path)
                # wb.close()
            else:
                wb = load_workbook(excel_file_path)
            # sheet = wb.active

            # check if the sheet exist with same name. if not, create a new sheet with that name.
            if not (sheet_name in wb.sheetnames):
                wb.create_sheet(sheet_name)
                # wb.save(excel_file_path)

            sheet = wb[sheet_name]
            if rename:
                if rename in wb.sheetnames:
                    CommonUtil.ExecLog(sModuleInfo, "Sheet name '%s' already exists, switching to that sheet" % rename, 2)
                    sheet = wb[rename]
                else:
                    sheet.title = rename

            # convert A1 like value to (1, 1) to identify excel column and row
            xy = coordinate_from_string(cell)  # returns ('A',1)
            column = column_index_from_string(xy[0])  # returns 1
            row = xy[1]

            # check if the value is list or not
            if isinstance(value, list):
                # put the data in column wise
                if len(value) > 0 and type(value[0]) == list and expand == "down":
                    value = list(map(list, zip(*value)))
                    expand = "right"
                if expand == "down":
                    for i, val in enumerate(value):
                        sheet.cell(row=row + i, column=column, value=val)
                else:
                    # put the data row wise
                    for i, val in enumerate(value):
                        if isinstance(value[0], list):
                            for j, v in enumerate(val):
                                sheet.cell(column=column + j, row=row, value=v)
                            row = row + 1
                        else:
                            sheet.cell(column=column + i, row=row, value=val)
            else:
                sheet[cell].value = value

            wb.save(excel_file_path)
            wb.close()

        else:
            if expand == "down":
                Transpose_condition = True
            else:
                expand = "right"
                Transpose_condition = False
            wb = xw.Book(excel_file_path)
            sheet = wb.sheets[sheet_name]
            sheet.range(cell).options(transpose=Transpose_condition).value = value
            # print(type(sheet.range(cell).value),".....",sheet.range(cell).value)
            wb.save(excel_file_path)

        CommonUtil.ExecLog(
            sModuleInfo,
            "Excel Data has been written successfully starting from %s cell and expanded to %s" % (cell, expand),
            1,
        )
        return "passed"

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def run_macro_in_excel(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        macro_name = ""
        excel_file_path = ""

        for row in data_set:
            if str(row[0]).strip().lower() == "macro name":
                macro_name = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "excel file path":
                excel_file_path = str(row[2]).strip()
                excel_file_path = CommonUtil.path_parser(excel_file_path)

        if macro_name == "" or excel_file_path == "":
            CommonUtil.ExecLog(
                sModuleInfo,
                "Excel file info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        wb = xw.Book(excel_file_path)
        app = wb.app
        macro_path = macro_name
        macro_vba = app.macro(macro_path)
        macro_vba()
        wb.save(excel_file_path)

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def excel_read(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        # module = "xlwings"
        module = "openpyxl"
        filepath = None
        sheet_name = None
        var_name = None
        cell_range = None
        expand = None
        structure_of_variable = None
        key_reference = None

        for left, mid, right in data_set:
            left = left.lower()
            if "module" in left:
                module = right.strip().lower()
            if "file path" in left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))
            if "sheet name" in left:
                sheet_name = right.strip()
            if "expand" in left:
                expand = right.strip().lower()
            if "cell range" in left:
                cell_range = right.strip()
            if "read from excel" in left:
                var_name = right.strip()
            if "structure of variable" in left:
                structure_of_variable = right.lower().strip()
                if structure_of_variable not in ("dictionary", "list of lists"):
                    CommonUtil.ExecLog(sModuleInfo, "Only 'list of lists' and 'dictionary' avaliable", 3)
                    return "zeuz_failed"
            if "key reference" in left:
                key_reference = right.lower().strip().replace(" ", "")
                if key_reference not in ("row1", "column1"):
                    CommonUtil.ExecLog(sModuleInfo, "Currently we only support Column 1 and Row 1", 3)
                    return "zeuz_failed"

        if module not in ("openpyxl", "xlwings"):
            CommonUtil.ExecLog(sModuleInfo, "Currently we only support 'openpyxl' and 'xlwings' modules", 3)
            return "zeuz_failed"

        if module == "openpyxl":
            # openpyxl_excel_read(filepath, sheet_name, var_name, cell_range, structure_of_variable, key_reference)
            from openpyxl import load_workbook
            from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
            wb = load_workbook(filepath, data_only=True)
            sheet = wb[sheet_name]
            if key_reference is None:
                key_reference = "row1"

            cell_data = []

            if ":" in cell_range:
                #splited the cell_range
                cell_range_split = cell_range.split(":")

                #converted the Cell_range index value into numerical index value
                xy1 = coordinate_from_string(cell_range_split[0])
                column1 = column_index_from_string(xy1[0])
                row1 = xy1[1]

                xy2 = coordinate_from_string(cell_range_split[1])
                column2 = column_index_from_string(xy2[0])
                row2 = xy2[1]

                #sorted the row and column according to cell_range
                if row1<row2:
                    row = row1
                    last_row = row2
                else:
                    row = row2
                    last_row = row1

                if column1<column2:
                    column = column1
                    last_column = column2
                else:
                    column = column2
                    last_column = column1

                if expand:
                    if expand == "table":
                        for i in range(row, sheet.max_row+1):
                            cell_data.append([cell.value for cell in sheet[i][column-1:sheet.max_column+1]])
                    if expand == "right":
                        for i in range(row, last_row+1):
                            cell_data.append([cell.value for cell in sheet[i][column-1:sheet.max_column+1]])
                    if expand == "down":
                        for i in range(row, sheet.max_row+1):
                            cell_data.append([cell.value for cell in sheet[i][column-1:last_column+1]])

                else:
                    for i in range(row, last_row+1):
                        cell_data.append([cell.value for cell in sheet[i][column-1:last_column+1]])
            else:
                xy = coordinate_from_string(cell_range)
                column = column_index_from_string(xy[0])
                row = xy[1]

                if expand:
                    if expand == "table":
                        for i in range(row, sheet.max_row+1):
                            cell_data.append([cell.value for cell in sheet[i][column-1:sheet.max_column+1]])
                    if expand == "right":
                        cell_data.append([cell.value for cell in sheet[row][column-1:sheet.max_column+1]])
                    if expand == "down":
                        for i in range(row, sheet.max_row+1):
                            cell_data.append([cell.value for cell in sheet[i][column-1:column]])

                else:
                    cell_data.append(sheet[cell_range].value)
            # wb.close()            # it does nothing
            # wb.save(filepath)     # Save does not work while

        else:
            wb = xw.Book(filepath)
            sheet = wb.sheets[sheet_name]
            if key_reference is None:
                key_reference = "row1"
            if expand:
            # expand can be 'table', 'down' and 'right'
                cell_data = sheet.range(cell_range).expand(expand).value
            else:
                cell_data = sheet.range(cell_range).value

            # Save file so that we don't see the "Want to save" dialog.
            wb.save()
            wb.close()

        if structure_of_variable == "dictionary":
            data_dict = {}
            if key_reference == "row1":
                row_data = list(map(list, zip(*cell_data)))
                for cells in row_data:
                    data_dict[cells[0]] = cells[1:]
            elif key_reference == "column1":
                for cells in cell_data:
                    data_dict[cells[0]] = cells[1:]
            cell_data = data_dict

        return sr.Set_Shared_Variables(var_name, cell_data)

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def excel_comparison(data_set):
    """Compares the given range of data from an excel sheet with another
      data source.

    Args:
        data_set: list[List[str]]

    Returns:
        "passed" if successful.
        "zeuz_failed" otherwise.
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        filepath = None
        sheet_name = None
        var_name = None
        cell_range = None
        expand = None
        compare_variable = None
        write_to = None

        for left, mid, right in data_set:
            left = left.lower()
            if "file path" in left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))
            if "sheet name" in left:
                sheet_name = right.strip()
            if "expand" in left:
                expand = right.strip()
            if "cell range" in left:
                cell_range = right.strip()
            if "compare variable" in left:
                compare_variable = right.strip()
            if "write to" in left:
                write_to = right.strip()
            if "excel comparison" in left:
                var_name = right.strip()

        wb = xw.Book(str(filepath))
        sheet = wb.sheets[sheet_name]

        if expand:
            # expand can be 'table', 'down' and 'right'
            cell_data = sheet.range(cell_range).expand(expand).value
        else:
            cell_data = sheet.range(cell_range).value

        result = list()

        # Get value from shared variables.
        value = sr.Get_Shared_Variables(compare_variable)

        if type(value) == type(cell_data) == list:
            for (src, dst) in zip(cell_data, value):
                # try converting to the type of excel value
                try:
                    type_name = type(src)
                    dst = type_name(dst)
                except:
                    pass
                result.append([src == dst])
        elif type(value) != list:
            dst = value
            for src in cell_data:
                result.append([src == dst])

        # Write the resulting difference to excel.
        sheet.range(write_to).value = result

        # Save into shared variables.
        sr.Set_Shared_Variables(var_name, result)

        # Save workbook.
        wb.save()
        wb.close()

        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
@deprecated
def get_excel_table(data_set):
    """DEPRECATED. Will be removed in a future release"""
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        sheet_name = ""
        first_cell_location = ""
        excel_file_path = ""
        var_name = ""

        for row in data_set:
            if str(row[0]).strip().lower() == "sheet name":
                sheet_name = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "first cell location":
                first_cell_location = str(row[2]).strip()
            elif str(row[0]).strip().lower() == "excel file path":
                excel_file_path = str(row[2]).strip()
                excel_file_path = Path(CommonUtil.path_parser(excel_file_path))
            elif (
                str(row[0]).strip().lower() == "variable name where data will be saved"
            ):
                var_name = str(row[2]).strip()

        if (
            sheet_name == ""
            or first_cell_location == ""
            or var_name == ""
            or excel_file_path == ""
        ):
            CommonUtil.ExecLog(
                sModuleInfo,
                "Excel file info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        wb = xw.Book(excel_file_path)
        sheet = wb.sheets[sheet_name]
        rng2 = sheet.range(first_cell_location).options(expand="table")

        value = rng2.value
        sr.Set_Shared_Variables(var_name, value)

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def split_string(data_set):
    """Splits a given string based on the given expression.

    Store the result (index 0 or 1) of the split in "variableName".

    Args:
        data_set: list[List[str]]

          index                     input parameter         0 or 1
          split expression          input parameter         abc
          source string             input parameter         hello abc world
          split string              common action           variableName

    Returns:
        "passed" if successful.
        "zeuz_failed" otherwise.
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        var_name = ""
        split_expression = ""
        source_string = ""

        for left, _, right in data_set:
            left = left.lower()
            if "split string" in left:
                var_name = right.strip()
            if "source string" in left:
                # Do not strip(), we do not know if it is desirable by user.
                source_string = right
            if "split expression" in left:
                split_expression = right

        # Validate data format.
        if "" in (var_name, split_expression, source_string):
            CommonUtil.ExecLog(sModuleInfo, "Invalid/missing data format.", 3)
            return "zeuz_failed"
        source_string = CommonUtil.parse_value_into_object(source_string)
        if type(source_string) != str:
            CommonUtil.ExecLog(sModuleInfo, "Got a %s object to split. Converting it to string before splitting" % type(source_string).__name__, 2)
            source_string = str(source_string)
        result = source_string.split(split_expression)

        # Save into shared variables.
        sr.Set_Shared_Variables(var_name, result)

        CommonUtil.ExecLog(
            sModuleInfo,
            "Split successfully\nString: \"%s\"\nSplit expression: \"%s\"" % (source_string, split_expression),
            1)
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@deprecated
@logger
def save_text_from_file_into_variable(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        import PyPDF2
        filepath = ""
        var_name = ""
        var_value = ""
        partial_path = False

        for left, mid, right in data_set:
            left = left.lower()
            if "file path" in left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))

            elif "save text from file into variable" in left:
                var_name = str(right).strip()

        if filepath == "" or var_name == "":
            CommonUtil.ExecLog(
                sModuleInfo,
                "Text file info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        if str(filepath).endswith("pdf"):
            pdfFileObj = open(filepath, "rb")
            pdfReader = PyPDF2.PdfFileReader(pdfFileObj)
            no_of_page = pdfReader.numPages

            i = 0
            while i < no_of_page:
                pageObj = pdfReader.getPage(i)
                var_value += pageObj.extractText()
                i += 1
        else:
            with open(filepath, "r") as file:
                data = file.read()
                var_value += data

        sr.Set_Shared_Variables(var_name, var_value)
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def Read_text_file(data_set):
    """
        This function reads the data from a .txt/.pdf/.json and saves it into the given variable.
        Both text and json file will be first read as text file and will save as a string into the variable.
        And if the `read as json` `optional parameter` as `true` that string variable will be converted to python json object.

        Args:
            data_set:
                file path       |element parameter      |path/to/the/file or %|attachment|%
                read as json    |optional parameter     |true
                read text file  |common action          |**variable_name** or %|previous_variable|%

        Returns:
            `passed` if success.
            `zeuz_failed` if fails.
        """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        import PyPDF2
        text_file_path = ""
        var_name = ""
        var_value = ""
        read_as_json = False

        for left, mid, right in data_set:
            if left.strip().lower() == "file path":
                text_file_path = CommonUtil.path_parser(right.strip())
            elif left.strip().lower() == "read as json" and right.strip().lower() in ("true", "yes", "ok", "enable", "accept"):
                read_as_json = True
            elif left.strip().lower() == "read text file":
                var_name = right.strip()

        if text_file_path == "" or var_name == "":
            CommonUtil.ExecLog(
                sModuleInfo,
                "Text file info not given properly, please see action help",
                3,
            )
            return "zeuz_failed"

        if "/" not in text_file_path and "\\" not in text_file_path:
            text_file_path = FileUtilities.get_home_folder() + os.sep + text_file_path

        if text_file_path.endswith("pdf"):
            pdfFileObj = open(text_file_path, "rb")
            pdfReader = PyPDF2.PdfReader(pdfFileObj)
            no_of_page = len(pdfReader.pages)

            i = 0
            while i < no_of_page:
                pageObj = pdfReader.pages[i]
                var_value += pageObj.extract_text()
                i += 1
        else:
            with open(text_file_path, "r") as file:
                data = file.read()
                var_value += data
                if read_as_json:
                    var_value = CommonUtil.parse_value_into_object(var_value)

        return sr.Set_Shared_Variables(var_name, var_value)
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def voice_command_response(step_data):
    """
    this action is used to communicate with voice activated device such as Alex.  the computer will speak out the wakeup word(s) such as
    (example: Alexa) followed by some commands (example: what is today's date).

    It will then listen for Alexa device to say something, and convert the sound to text

    voice command response        common action         <variable of  output text>
    wakeup command                input parameter        Alexa
    voice command                 input parameter        What is today's date
    voice name                    optional parameter     default
    voice speed                   optional parameter     140
    voice language                optional parameter     EN
    microphone number             optional parameter     1


    voice_command, voice_wakeup_command, voice_speed = '140', voice_name = 'default', microphone_number = '1'
    ****** This action needs more work to set voice name and language
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        import pyttsx3
        import speech_recognition

        recognizer = speech_recognition.Recognizer()
        engine = pyttsx3.init()

        # collecting data
        var_name = False
        voice_wakeup_command = False
        voice_command = False
        microphone_number = "1"
        voice_speed = "140"
        voice_name = "default"

        for each_step_data_item in step_data:
            if each_step_data_item[0].strip() == "voice command response":
                var_name = each_step_data_item[2].strip()
            if each_step_data_item[0].strip() == "wakeup command":
                voice_wakeup_command = each_step_data_item[2].strip()
            if each_step_data_item[0].strip() == "voice command":
                voice_command = each_step_data_item[2].strip()
            if each_step_data_item[0].strip() == "voice name":
                voice_name = each_step_data_item[2].strip()
            if each_step_data_item[0].strip() == "voice speed":
                voice_speed = each_step_data_item[2].strip()
            if each_step_data_item[0].strip() == "voice language":
                voice_language = each_step_data_item[2].strip()
            if each_step_data_item[0].strip() == "microphone number":
                microphone_number = each_step_data_item[2].strip()

        # data validation for mendatory fields
        if var_name == False:
            CommonUtil.ExecLog(sModuleInfo, "variable name cannot be missing", 3)
            return "zeuz_failed"
        if var_name == "":
            CommonUtil.ExecLog(sModuleInfo, "variable name cannot be missing", 3)
            return "zeuz_failed"
        if voice_wakeup_command == False:
            CommonUtil.ExecLog(sModuleInfo, "Voice wakeup command cannot be empty", 3)
            return "zeuz_failed"
        if voice_command == False:
            voice_command.ExecLog(sModuleInfo, "Voice command cannot be empty", 3)
            return "zeuz_failed"

        engine.setProperty("rate", int(voice_speed))
        microphone = speech_recognition.Microphone(
            device_index=int(microphone_number)
        )  # Adjust microphone index if you have more than 1
        # check that recognizer and microphone arguments are appropriate type
        if not isinstance(recognizer, speech_recognition.Recognizer):
            CommonUtil.ExecLog(sModuleInfo, "Unable to initialize voice recorder", 3)
            return "zeuz_failed"
        if not isinstance(microphone, speech_recognition.Microphone):
            CommonUtil.ExecLog(
                sModuleInfo, "Unable to initialize microphone for voice recorder", 3
            )
            return "zeuz_failed"
        with microphone as source:
            CommonUtil.ExecLog(
                sModuleInfo, "Waking up and speaking to voice commands", 1
            )
            recognizer.adjust_for_ambient_noise(
                source
            )  # analyze the audio source for 1 second and adjust the recognizer sensitivity to ambient noise
            engine.say(voice_wakeup_command)
            engine.runAndWait()
            engine.say(voice_command)
            engine.runAndWait()
            audio = recognizer.listen(source)  # record audio
        CommonUtil.ExecLog(
            sModuleInfo, "Communicating with google speech to text converter...", 1
        )
        voice_to_text_result = "Not able to translate voice to text"
        try:
            voice_to_text_result = recognizer.recognize_google(audio)
        except speech_recognition.RequestError:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Google speech to text converter API was unreachable or unresponsive",
                3,
            )
            return "zeuz_failed"
        except speech_recognition.UnknownValueError:
            CommonUtil.ExecLog(
                sModuleInfo, "Google speech to text could not translate", 3
            )
            return "zeuz_failed"
        CommonUtil.ExecLog(
            sModuleInfo,
            "Your speech to text from %s was translated to be: %s"
            % (voice_wakeup_command, voice_to_text_result),
            1,
        )

        sr.Set_Shared_Variables(var_name, voice_to_text_result)
        return "passed"
    except Exception:
        exc_type, exc_obj, exc_tb = sys.exc_info()
        fname = os.path.split(exc_tb.tb_frame.f_code.co_filename)[1]
        Error_Detail = (
            (str(exc_type).replace("type ", "Error Type: "))
            + ";"
            + "Error Message: "
            + str(exc_obj)
            + ";"
            + "File Name: "
            + fname
            + ";"
            + "Line: "
            + str(exc_tb.tb_lineno)
        )
        CommonUtil.ExecLog(
            sModuleInfo,
            "Unable to communicate or record the response from voice activated device.  Error: %s"
            % (Error_Detail),
            3,
        )
        return "zeuz_failed"


# Gloabal variable actions
@logger
def get_global_list_variable(data_set):
    # get the global list variable content
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        run_id = sr.Get_Shared_Variables("run_id")

        for row in data_set:
            if (
                str(row[1]).strip().lower() == "element parameter"
                or "optional parameter" in str(row[1]).strip().lower()
            ):
                key = str(row[0]).strip()

                value = MainDriverApi.get_global_list_variable(key)
                sr.Set_Shared_Variables(key, value)
                CommonUtil.ExecLog(
                    sModuleInfo, "Got global variable %s='%s'" % (key, value), 1
                )
                # for key in dict:
                #     sr.Set_Shared_Variables(key, dict[key])
                #     CommonUtil.ExecLog(sModuleInfo, "Got server variable %s='%s'" % (key, dict[key]), 1)

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def append_to_global_list_variable(data_set):
    # append an item to global list variable
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        run_id = sr.Get_Shared_Variables("run_id")

        for row in data_set:
            if (
                str(row[1]).strip().lower() == "element parameter"
                or "optional parameter" in str(row[1]).strip().lower()
            ):
                key = str(row[0]).strip()
                value = str(row[2]).strip()
                # call main driver to send var to server
                MainDriverApi.append_to_global_list_variable(key, value)
                CommonUtil.ExecLog(
                    sModuleInfo,
                    f"append value : {value} to global variable {key} complete",
                    1,
                )

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def remove_item_from_global_list_variable(data_set):
    # remove an item from a global list variable
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        run_id = sr.Get_Shared_Variables("run_id")

        for row in data_set:
            if (
                str(row[1]).strip().lower() == "element parameter"
                or "optional parameter" in str(row[1]).strip().lower()
            ):
                key = str(row[0]).strip()
                value = str(row[2]).strip()
                # call main driver to send var to server
                MainDriverApi.remove_item_from_global_list_variable(key, value)
                CommonUtil.ExecLog(
                    sModuleInfo,
                    f"remove value : {value} from global variable {key} complete",
                    1,
                )

        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def save_variable_by_list_difference(data_set):
    import ast

    """ save a variable by comparing two lists, here compare means set difference """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    saved_variable_name = ""
    variable1 = ""
    variable2 = ""
    variable_value = ""
    for each in data_set:
        if each[1] == "element parameter":
            if each[0] == "Variable1":
                variable1 = each[2]
            elif each[0] == "Variable2":
                variable2 = each[2]
            else:
                saved_variable_name = each[2]

    if variable1 and variable2:
        variable1_list = set(ast.literal_eval(variable1))
        variable2_list = set(ast.literal_eval(variable2))
        variable_value = list(variable1_list - variable2_list)[0]
        return sr.Set_Shared_Variables(saved_variable_name, variable_value)
    else:
        return "zeuz_failed"

@logger
def validate_list_order(data_set):
    """ To validate whether a list is in ascending or in descending order
    Example 1:
    Field	             Sub Field	            Value
    order type           element parameter	    ascending
    validate order       common action  	    [1,2,3.5]

    Example 2:
    Field	             Sub Field	            Value
    order type           element parameter	    descending
    validate order       common action  	    %|var|%

    Example 3:
    Field	             Sub Field	            Value
    order type           element parameter	    descending
    case sensitivity     optional parameter     False
    validate order       common action  	    ["c","A","3","t"]
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    case_sensitivity = True
    order_type = ""
    ignore = []
    for left, mid, right in data_set:
        left = left.strip().lower()
        right = right.strip()
        if left == "validate order":
            try:
                value = right
                value = CommonUtil.parse_value_into_object(value)
            except:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Couldn't parse your list",
                    3,
                )
                return "zeuz_failed"
        elif left == "case sensitivity":
            case_sensitivity = False if right.lower() == "false" else True
        elif left == "order type":
            order_type = right.lower()
        elif left == "ignore items":
            ign = CommonUtil.parse_value_into_object(right)
            if isinstance(ign, list):
                ignore += ign
            else:
                ignore.append(ign)

    if not isinstance(value, list):
        CommonUtil.ExecLog(
            sModuleInfo,
            'This action works only for simple lists. Such as [1, 2.5, 3] or ["c","a","t"]',
            3
        )
        return "zeuz_failed"
    if ignore:
        msg = 'Ignoring following items:'
        for each in ignore:
            msg += "\n" + str(each) + " " + str(type(each))
            i = 0
            while True:
                if i >= len(value):
                    break
                if value[i] == each:
                    del value[i]
                    i -= 1
                i += 1
        CommonUtil.ExecLog("", msg, 1)
    actual_val = copy.deepcopy(value)
    if isinstance(value[0], str) and not case_sensitivity:
        try:
            for i in range(len(value)):
                value[i] = value[i].lower()
        except:
            CommonUtil.ExecLog(
                sModuleInfo,
                'Please provide a simple list of numbers or list of strings.Such as [1, 2.5, 3] or ["c","a","t"]',
                3
            )
            return "zeuz_failed"

    if order_type not in ("ascending", "descending"):
        CommonUtil.ExecLog(
            sModuleInfo,
            "Order type should be provided between 'ascending' or 'descending' Taking 'ascending' by default ",
            2
        )
        order_type = "ascending"

    try:
        if order_type == "ascending":
            val_index = sorted(enumerate(value), key=lambda x: x[1], reverse=False)
            sorted_value = [i[1] for i in val_index]
            if sorted_value == value:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    'Your list is in ascending order',
                    1
                )
                return "passed"
            else:
                order = "descending" if sorted(value, reverse=True) == value else "random"
                if order == "descending":
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        'Your list is not in ascending order. Its in descending order',
                        3
                    )
                else:
                    Actual_sorted = [actual_val[i[0]] for i in val_index]
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        'Your list is not in ascending order. Its in random order\n' +
                        'The following list will be in ascending order for case sensitivity = %s\n%s' % (case_sensitivity, Actual_sorted),
                        3
                    )
                return "zeuz_failed"
        elif order_type == "descending":
            val_index = sorted(enumerate(value), key=lambda x: x[1], reverse=True)
            sorted_value = [i[1] for i in val_index]

            if sorted_value == value:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    'Your list is in descending order',
                    1
                )
                return "passed"
            else:
                order = "ascending" if sorted(value, reverse=False) == value else "random"
                if order == "ascending":
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        'Your list is not in descending order. Its in ascending order',
                        3
                    )
                else:
                    Actual_sorted = [actual_val[i[0]] for i in val_index]
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        'Your list is not in descending order. Its in random order\n' +
                        'The following list will be in descending order for case sensitivity = %s\n%s' % (case_sensitivity, Actual_sorted),
                        3
                    )
                return "zeuz_failed"
    except:
        CommonUtil.ExecLog(
            sModuleInfo,
            'Please provide a simple list of numbers or list of strings.Such as [1, 2.5, 3] or ["c","a","t"]',
            3
        )
        return "zeuz_failed"


def _print(*args, sep=' ', end='\n', file=None, dont_send=False):
    if dont_send:
        return print(*args, sep=sep, end=end, file=file)

    sModuleInfo = "execute_python_code" + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, sep.join([str(i) for i in args])+end, 1, print_Execlog=False)
    print(*args, sep=sep, end=end, file=file)


@logger
def execute_python_code(data_set):
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        inp, out_var, main_function, Code, filepath_code = "", "", "", "", ""
        for left, mid, right in data_set:
            left = left.strip().lower()
            if left == "file path":
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))
                with open(filepath, "r") as file:
                    filepath_code = file.read()
            elif left == "import files":
                import_paths = CommonUtil.parse_value_into_object(right.strip())
                if type(import_paths) == str:
                    import_paths = [import_paths]
                for path in import_paths:
                    if Path(path).is_dir() and path not in sys.path:
                        sys.path.append(path)
                    if Path(path).is_file():
                        if Path(path).parent.__str__() not in sys.path:
                            sys.path.append(Path(path).parent.__str__())
            elif left == "execute python code":
                Code = right

        Code = filepath_code if filepath_code else Code
        sr.shared_variables["print"] = _print
        previous_vars = set(sr.shared_variables)

        try:
            compiled = compile(Code, "<execute_python_code>", "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
            result = eval(compiled, sr.shared_variables)
            if inspect.iscoroutine(result):
                asyncio.run(result)
        except: return CommonUtil.Exception_Handler(sys.exc_info())

        try:
            current_vars = set(sr.shared_variables)
            new_variables = current_vars - previous_vars - {'__builtins__'}
            removed_variables = previous_vars - current_vars  - {'__builtins__'}

            text = ("Newly declared variables:\n" +
                    "\n".join([f"{str(i)[:50] + (' ...' if len(str(i)) > 50 else '')} = {str(sr.shared_variables[i])[:200] + (' ...' if len(str(sr.shared_variables[i])) > 200 else '')}" for i in new_variables]) if new_variables else ""
                    )
            text += (
                "\n\nBy default all the newly declared variables, functions are added in shared_variables\n" +
                "and accessible in next python_code action or in %| |%.\n" +
                "But if you dont want your newly declared variables accessible in next actions\n" +
                "Cleanup the variables at the end of the code. Such as:\n" +
                "del account_name\ndel function_name" if new_variables and CommonUtil.debug_status else ""
            )
            text += "\nRemoved variables:\n" + "\n".join([f"{i} = {str(sr.shared_variables[i])[:200]}" for i in removed_variables]) if removed_variables else ""
            CommonUtil.ExecLog(sModuleInfo, text, 5)

            for var in sr.shared_variables:
                if var.startswith("zeuz_session_"):
                    CommonUtil.global_var[var] = sr.Get_Shared_Variables("run_id")
            CommonUtil.ExecLog(sModuleInfo, "Executed the python code which was provided", 1)
            return "passed"
        except:
            pass
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def csv_read(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        filepath = None
        delimiter = ","
        delimiter_support = {
            "comma": ",",
            "semicolon": ";",
            "dot": ".",
            "colon": ":",
            "dash": "-",
            "space": " ",
            "tab": "\t",
            "pipe": "|",
            "asterisk": "*",
            "plus": "+",
            "slash": "/",
            "backslash": "\\",
        }
        var_name = ""
        structure = "list of dictionaries"
        allowed_list = None
        map_key_names = None
        Integer, Float, Bool = [], [], []
        Python_mod = False
        for left, _, right in data_set:
            left = left.lower().strip()
            if "file path" == left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))

            elif "delimiter" == left:
                right = right.strip()
                if right in delimiter_support:
                    delimiter = delimiter_support[right]
                else:
                    delimiter = right
            elif "structure of the variable" == left:
                pass    # "list of dictionaries" for now. Will implement more structures in future
            elif "allowed list" == left:
                allowed_list = CommonUtil.parse_value_into_object(right.strip())
                if isinstance(allowed_list, str):
                    allowed_list = [allowed_list]
                if not isinstance(allowed_list, list):
                    allowed_list = None
                    CommonUtil.ExecLog(sModuleInfo, "Did not get 'Allowed list' as a list. Ignoring this parameter", 2)
            elif "map key names" == left:
                map_key_names = CommonUtil.parse_value_into_object(right.strip())
                if not isinstance(map_key_names, dict):
                    map_key_names = None
                    CommonUtil.ExecLog(sModuleInfo, "Did not get 'Map key names' as a dictionary. Ignoring this parameter", 2)
            elif "convert" in left:
                fields = CommonUtil.parse_value_into_object(right.strip())
                if "int" in left:
                    if isinstance(fields, str):
                        Integer.append(fields)
                    elif isinstance(fields, list):
                        Integer += fields
                elif "float" in left:
                    if isinstance(fields, str):
                        Float.append(fields)
                    elif isinstance(fields, list):
                        Float += fields
                elif "bool" in left:
                    if isinstance(fields, str):
                        Bool.append(fields)
                    elif isinstance(fields, list):
                        Bool += fields
                elif "str" in left:
                    pass    # every field is already in string in csv
            elif "pythonmodule" == left.replace(" ", "").replace("_", "").replace("-", "").lower():
                r = right.strip()
                sys.path.append(os.path.dirname(r))
                try:
                    filename = os.path.basename(r)
                    filename = filename[:filename.find(".")] if "." in filename else filename
                    exec("import " + filename)
                    module = eval(filename)
                    fun_list = dict(inspect.getmembers(module, inspect.isfunction))
                    Python_mod = True
                except:
                    return CommonUtil.Exception_Handler(sys.exc_info())
            elif "read from csv" == left:
                var_name = right.strip()

        with open(filepath, "r") as csv_file:
            if structure == "list of dictionaries":
                csv_read_data = csv.DictReader(csv_file, delimiter=delimiter)
                # data_to_save = [line for line in csv_read_data]
                if csv_read_data.fieldnames[0].startswith("\u00ef\u00bb\u00bf"):
                    csv_read_data.fieldnames[0] = csv_read_data.fieldnames[0][3:]
                data_to_save = []
                not_exist = []
                for line in csv_read_data:
                    if allowed_list is not None:
                        temp = {}
                        for i in line:
                            if i in allowed_list:
                                temp[i] = line[i]
                        line = temp
                    if map_key_names is not None:
                        for i in map_key_names:
                            if i in line:
                                line[map_key_names[i]] = line.pop(i)
                    if Integer:
                        for i in Integer:
                            if i in line:
                                try:
                                    line[i] = int(line[i])
                                except:
                                    CommonUtil.ExecLog("", "Could not convert '%s' into integer of '%s' key. Keeping as it is" % (line[i], i), 2)
                            elif i not in not_exist:
                                not_exist.append(i)
                                CommonUtil.ExecLog("", "'%s' key does not exist for converting to integer", 2)
                    if Float:
                        for i in Float:
                            if i in line:
                                try:
                                    line[i] = float(line[i])
                                except:
                                    CommonUtil.ExecLog("", "Could not convert '%s' into float of '%s' key. Keeping as it is" % (line[i], i), 2)
                            elif i not in not_exist:
                                not_exist.append(i)
                                CommonUtil.ExecLog("", "'%s' key does not exist for converting to float" % i, 2)
                    if Bool:
                        for i in Bool:
                            if i in line:
                                try:
                                    val = line[i].strip().lower()
                                    if val == "true":
                                        line[i] = True
                                    elif val == "false":
                                        line[i] = False
                                    else:
                                        CommonUtil.ExecLog("", "Could not convert '%s' into boolean of '%s' key. Keeping as it is" % (line[i], i), 2)
                                except:
                                    CommonUtil.ExecLog("", "Could not convert '%s' into boolean of '%s' key. Keeping as it is" % (line[i], i), 2)
                            elif i not in not_exist:
                                not_exist.append(i)
                                CommonUtil.ExecLog("", "'%s' key does not exist for converting to boolean" % i, 2)
                    if Python_mod:
                        for i in line:
                            temp = line[i].strip()
                            if "(" in temp and temp.endswith(")") and temp.split("(")[0] in fun_list:
                                line[i] = fun_list[temp.split("(")[0]](*eval("["+temp.split("(")[1][:-1] + "]"))


                    data_to_save.append(line)
        CommonUtil.ExecLog(sModuleInfo, "Extracted CSV data with '%s' delimiter and saved data as %s format" % (delimiter, structure), 1)
        sr.Set_Shared_Variables(var_name, data_to_save)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def csv_write(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        filepath = None
        value = ""
        structure = "list of lists"
        for left, _, right in data_set:
            left = left.lower().strip()
            if "file path" == left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))
            elif "structure of the variable" == left:
                pass    # "list of dictionaries" for now. Will implement more structures in future
            elif "write into csv" == left:
                value = right.strip()

        with open(filepath, "w", newline='') as csv_file:
            if structure == "list of lists":
                value = CommonUtil.parse_value_into_object(value)
                if not (type(value) == list and type(value[0]) == list):
                    CommonUtil.ExecLog(sModuleInfo, "The structure of the value is not 'list of lists'", 3)
                    return "zeuz_failed"
                writer = csv.writer(csv_file)
                writer.writerows(value)
                # for each in value:
                #     writer.writerow(each)

        CommonUtil.ExecLog(sModuleInfo, "Data successfully writen in CSV file", 1)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def yaml_read(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        filepath = None
        var_name = ""
        for left, _, right in data_set:
            left = left.lower().strip()
            if "file path" == left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))
            elif "read from yaml" == left:
                var_name = right.strip()

        with open(filepath) as yaml_file:
            data_to_save = yaml.load(yaml_file, Loader=yaml.FullLoader)

        CommonUtil.ExecLog(sModuleInfo, "Extracted yaml data successfully", 1)
        return sr.Set_Shared_Variables(var_name, data_to_save)

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def yaml_write(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        filepath = None
        value = ""
        for left, _, right in data_set:
            left = left.lower().strip()
            if "file path" == left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))
            elif "write into yaml" == left:
                value = CommonUtil.parse_value_into_object(right)

        with open(filepath, 'w') as yaml_file:
            yaml.dump(value, yaml_file, sort_keys=False)

        CommonUtil.ExecLog(sModuleInfo, "yaml data was written successfully", 1)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def text_write(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        filepath = None
        value = ""
        line_no = None
        operation = "overwrite"
        for left, _, right in data_set:
            left = left.lower().strip()
            if "file path" == left:
                filepath = right.strip()
                filepath = CommonUtil.path_parser(filepath)

            elif "line no" == left:
                line_no = CommonUtil.parse_value_into_object(right.strip())
            elif "write into text file" == left:
                value = right
            elif "operation" == left:
                Right = right.strip().lower()
                if Right == "append":
                    operation = Right
                elif Right in ("overwrite", "rewrite", "new"):
                    pass
                else:
                    CommonUtil.ExecLog(sModuleInfo, 'We only support "New", "Overwrite" and "Append" operations', 3)
                    return "zeuz_failed"

        if line_no is not None:
            with open(filepath) as text_file:
                lines = text_file.readlines()
            if not value.endswith("\n"):
                value = value + "\n"
            lines[line_no] = value
            with open(filepath, "w") as text_file:
                text_file.writelines(lines)
            CommonUtil.ExecLog(sModuleInfo, "%s no line of %s was changed with the given text successfully" % (str(line_no), str(filepath)), 1)

        elif operation == "append":
            exist = os.path.exists(filepath)
            with open(filepath, 'a') as text_file:
                text_file.write(value)
            if exist:
                CommonUtil.ExecLog(sModuleInfo, "Appended the given text into: %s" % str(filepath), 1)
            else:
                CommonUtil.ExecLog(sModuleInfo, "The file does not exist so creating a new file into: %s" % str(filepath), 1)

        elif operation == "overwrite":
            exist = os.path.exists(filepath)
            with open(filepath, 'w') as text_file:
                text_file.write(value)
            if exist:
                CommonUtil.ExecLog(sModuleInfo, "Overwritten the given text into: %s" % str(filepath), 1)
            else:
                CommonUtil.ExecLog(sModuleInfo, "The file does not exist so creating a new file into: %s" % str(filepath), 1)

        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def modify_datetime(data_set):
    """
    This action allows you to modify the date and time of a given datetime
    object or today's date.
    """
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

        from datetime import datetime, timedelta
        from dateutil import parser

        data = None
        var_name = None
        current_format = None
        target_format = None

        fields = ["years", "months", "days", "hours", "minutes", "seconds"]

        def perform_mod(op, val, t):
            """
            op: one of the "fields" values.
            t: datetime object
            val: value to set.
            """

            try:
                converted_val = int(val)

                if val[0] in ("+", "-",):
                    # Convert years and months to days, since timedelta does not
                    # support them.
                    # WARNING: This does not take into account the differences
                    # of days in different months (28, 29, 30, 31). It also does
                    # not take into account whether the year is a leap year.
                    if op == "months":
                        converted_val *= 30
                        op = "days"
                    elif op == "years":
                        converted_val *= 365
                        op = "days"

                    # A relative change of datetime is requested
                    delta = timedelta(**{op: converted_val})
                    t += delta
                else:
                    # A fixed change of datetime is requested
                    t = t.replace(**{op[:-1]: converted_val})

            except:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Failed to modify the '%s' of the given datetime: '%s'\n"
                    "Invalid value: %s" % (t, t, val),
                    3
                )
                traceback.print_exc()

            return t

        for left,mid,right in data_set:
            if "current format" == left.lower() or "format" == left.lower():
                current_format = right
            if "target format" == left.lower():
                target_format = right

        if current_format:
            if os.name == "nt":
                current_format = current_format.replace("%-d", "%#d").replace("%-m", "%#m").replace("%-H", "%#H").replace("%-I", "%#I").replace("%-M", "%#M").replace("%-S", "%#S").replace("%-j", "%#j")
        else:
            CommonUtil.ExecLog(sModuleInfo, "current format parameter is not provided",3)
            return CommonUtil.Exception_Handler(sys.exc_info())

        for left, mid, right in data_set:
            left = left.strip().lower()
            if "data" in left:
                if right.strip().lower() == "today":
                    data = datetime.today()
                    _current_format = current_format
                elif right.strip().lower() in ("monday","tuesday","wednesday","thursday","friday","saturday","sunday"):
                    data = parser.parse(right.strip())
                else:
                    if current_format:
                        _current_format = current_format.replace("%-","%").replace("%#","%")
                        data = datetime.strptime(right.strip(),_current_format)
                    else:
                        data = parser.parse(right.strip())
                continue
            if "action" in mid:
                var_name = right.strip()
                continue

            right = right.strip()
            if left in fields:
                data = perform_mod(left, right, data)

        if target_format:
            # Convert the datetime object to a new format string
            data = data.strftime(target_format)
        else:
            data = data.strftime(_current_format)

        CommonUtil.ExecLog(sModuleInfo, "Modified datetime. New value: %s" % data, 1)
        return sr.Set_Shared_Variables(var_name, data)
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def replace_string(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        src_str = ""
        old_value = ""
        new_value = ""
        var_name = None

        for left, mid, right in data_set:
            left = left.lower().strip()
            if "source" in left:
                src_str = CommonUtil.parse_value_into_object(right)
                if type(src_str) != str:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Got a %s object to split. Converting it to string before splitting" % type(src_str).__name__,
                        2)
                    src_str = str(src_str)
            elif "find" in left:
                old_value = CommonUtil.parse_value_into_object(right)
            elif "replace with" in left:
                new_value = CommonUtil.parse_value_into_object(right)
            elif "action" in mid:
                var_name = right

        result_str = src_str.replace(old_value, new_value)

        CommonUtil.ExecLog(sModuleInfo, "Replaced '%s' with '%s'" % (old_value, new_value), 1)
        return sr.Set_Shared_Variables(var_name, result_str)

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def delete_mail_action(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        imap_host = ""
        imap_user = ""
        select_mailbox = ""
        imap_pass = ""
        subject_to_check = ""
        body = ""
        sender_email = ""
        receiver_email = ""
        flagged_email =""
        check_email =""
        exact_date = ""
        after_date = ""
        before_date = ""
        wait = 10.0

        for left, mid, right in data_set:
            left = left.strip().lower()
            right = right.strip()
            if "imap host" == left:
                imap_host = right
            elif "imap user" == left:
                imap_user = right
            elif "inbox" == left:
                select_mailbox = right
            elif "imap pass" == left:
                imap_pass = right
            elif "subject" == left:
                subject_to_check = right
            elif "text" == left:
                body = right
            elif "sender email" == left:
                sender_email = right
            elif "receiver email" == left:
                receiver_email = right
            elif "flagged email" == left:
                flagged_email = right.lower()
            elif "checked email" == left:
                check_email = right.lower()
            elif "exact date" == left:
                exact_date = right
            elif "after date" == left:
                after_date = right
            elif "before date" == left:
                before_date = right
            elif "wait" == left:
                wait = float(right.strip())

        if imap_host == "" or imap_user == "" or imap_pass == "" or select_mailbox == "":
            CommonUtil.ExecLog(sModuleInfo, "Please provide the imap credentials for your mail server, see action help", 3)
            return "zeuz_failed"

        delete_mail(
            imap_host,
            imap_user,
            select_mailbox,
            imap_pass,
            subject_to_check,
            body,
            sender_email,
            receiver_email,
            flagged_email,
            check_email,
            exact_date,
            after_date,
            before_date,
            wait
        )
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def save_mail_action(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        imap_host = ""
        imap_user = ""
        select_mailbox = ""
        imap_pass = ""
        subject_to_check = ""
        text = ""
        sender_email = ""
        receiver_email = ""
        flagged_email = ""
        check_email = ""
        exact_date = ""
        after_date = ""
        before_date = ""
        variable_name = None
        wait = 10.0
        attachment_path = ""

        for left, mid, right in data_set:
            left = left.lower().strip()
            right = right.strip()
            if "imap host" == left:
                imap_host = right
            elif "imap user" == left:
                imap_user = right
            elif "inbox" == left:
                select_mailbox = right
            elif "imap pass" == left:
                imap_pass = right
            elif "subject" == left:
                subject_to_check = right
            elif "text" == left:
                text = right
            elif "sender email" == left:
                sender_email = right
            elif "receiver email" == left:
                receiver_email = right
            elif "flagged email" == left:
                flagged_email = right.lower()
            elif "checked email" == left:
                check_email = right.lower()
            elif "exact date" == left:
                exact_date = right
            elif "after date" == left:
                after_date = right
            elif "before date" == left:
                before_date = right
            elif "action" == mid:
                variable_name = right.strip()
            elif "wait" == left:
                wait = float(right.strip())
            elif "attachment directory" in left:
                attachment_path = CommonUtil.path_parser(right)

        if imap_host == "" or imap_user == "" or imap_pass == "" or select_mailbox == "":
            CommonUtil.ExecLog(sModuleInfo, "please provide the imap credentials for your mail server, see action help", 3)
            return "zeuz_failed"
        if variable_name == "":
            CommonUtil.ExecLog(sModuleInfo, "please provide variable name", 3)
            return "zeuz_failed"

        result = save_mail(
            imap_host,
            imap_user,
            select_mailbox,
            imap_pass,
            subject_to_check,
            text,
            sender_email,
            receiver_email,
            flagged_email,
            check_email,
            exact_date,
            after_date,
            before_date,
            attachment_path,
            wait,
        )

        sr.Set_Shared_Variables(variable_name, result)
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def search_and_save_text(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        variable_name = None
        data = None
        user_given_data = None

        for left, mid, right in data_set:
            left = left.strip().lower()
            if "pattern to match" in left:
                user_given_data = right
            elif "data" in left:
                data = right
            elif "action" in mid:
               variable_name = right.strip()

        variable_value = re.findall(user_given_data, data)
        sr.Set_Shared_Variables(variable_name, variable_value)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def skip_testcases(data_set):
    """
    usage: this action will skip all/selected/with in range test cases in a same run id
    data set: skip testcases | common action | skip remaining
              skip testcases | common action | 6716, 6714
              skip testcases | common action | 6716-6720
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        test_cases = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "skip testcases" in left:
                test_cases = right.strip()

        run_id = sr.Get_Shared_Variables("run_id")
        if run_id not in CommonUtil.skip_testcases:
            CommonUtil.skip_testcases[run_id] = []
        if test_cases == 'skip remaining':
            CommonUtil.skip_testcases[run_id].append(test_cases)
            CommonUtil.ExecLog(sModuleInfo, "Skipped Running Remaining All Test Cases")
        else:
            for test_case in test_cases.split(","):
                if '-' in test_case:
                    range_start, range_end = map(int, test_case.split('-'))
                    CommonUtil.skip_testcases[run_id].append(range(range_start, range_end))
                else:
                    tc_num = int(test_case.split('-')[0])
                    CommonUtil.skip_testcases[run_id].append(tc_num)
            CommonUtil.ExecLog(sModuleInfo, "Skipped Running Selected Test Case")
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def custom_step_duration(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        for left, mid, right in data_set:
            if "action" in mid:
               value = right.strip()
        dot = value.count(".")
        if dot == 0:
            value += ".000"
        elif dot != 1:
            CommonUtil.ExecLog(sModuleInfo, "Please provide in valid time format- HH:MM:SS.mmm", 3)
            return "zeuz_failed"
        else:
            value = value.split(".")
            value = value[0] + "." + str(round(float("." + value[-1]), 3))[2:]
            value += "0" * (3-len(value.split(".")[-1]))
        colon = 2 - value.count(":")
        if colon < 0:
            CommonUtil.ExecLog(sModuleInfo, "Please provide in valid time format- HH:MM:SS.mmm", 3)
            return "zeuz_failed"
        for i in range(colon):
            value = "00:" + value
        CommonUtil.custom_step_duration = value
        CommonUtil.ExecLog(sModuleInfo, "%s is set as step duration" % value, 1)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def random_email_generator(data_set):

    """
    usage: This action allows you to create random email
    dataset : random email generator | common action | var_name
    return : email address in string
    note: email will be the variable name to store
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        var_variable = None
        for left, mid, right in data_set:
            mid = mid.strip().lower()
            if "action" in mid:
               var_variable = right.strip()

        if var_variable is None:
            CommonUtil.ExecLog(sModuleInfo, "Please provide variable name to store results", 3)
            return "zeuz_failed"
        mail_fac = random_mail_factory()
        if mail_fac is None:
            CommonUtil.ExecLog(sModuleInfo, "Unable to create random mailbox. None of the temporary email services are reachable", 3)
            return "zeuz_failed"
        var_email_creds = mail_fac.connection_creds #return random email address

        CommonUtil.ExecLog(sModuleInfo, "Created random email address '%s' " % (var_email_creds), 1)
        sr.Set_Shared_Variables("random_email_factory", mail_fac)
        return sr.Set_Shared_Variables(var_variable, var_email_creds) #saved in shared variable inside variable key


    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def random_email_read(data_set):

    """
    usage: This action allows you to read email which are created using our random email generator action
    dataset :
        address | input parameter | address
        wait    | optional parameter| 10
        random email read | common action | var_name

    return : return a dictionary which has one key(email)-value(list of emails)
    note: address is the random email ,result will be the variable name to store
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_email = None
        var_variable = None
        wait = 10

        for left, mid, right in data_set:
            left = left.strip().lower()
            mid = mid.strip().lower()
            if "address" in left:
               var_email = right.strip()
            elif "action" in mid:
                var_variable = right.strip()
            elif "wait" == left:
                wait = float(right.strip())

        if var_variable is None:
            CommonUtil.ExecLog(sModuleInfo, "Please provide variable name to store results", 3)
            return "zeuz_failed"

        if var_email is None:
            CommonUtil.ExecLog(sModuleInfo, "Please provide email address", 3)
            return "zeuz_failed"

        CommonUtil.ExecLog(sModuleInfo, "Waiting for %s seconds to receive the mail" % (wait), 1)
        start = time.time()
        while True:
            mail_fac = sr.Get_Shared_Variables("random_email_factory")
            if isinstance(var_email,str):
                var_email = eval(var_email)
            try:
                res = mail_fac.checkMails(var_email)
            except requests.exceptions.RequestException as e:
                if is_temporary_mail_error(e) and time.time() < start + wait:
                    CommonUtil.ExecLog(sModuleInfo, "Could not check mails, will retry: %s" % e, 2)
                    time.sleep(5)  # rate limited or a network blip, give the service a moment
                    continue
                CommonUtil.ExecLog(sModuleInfo, "Could not check mails for '%s': %s" % (var_email['email'], e), 3)
                return "zeuz_failed"
            if len(res[var_email['email']]) > 0:
                break
            if start + wait < time.time():
                CommonUtil.ExecLog(sModuleInfo, "No email found  for '%s' after waiting %s seconds. You may need to increase wait time" % (var_email, wait), 1)
                return sr.Set_Shared_Variables(var_variable, res)  # saved in shared variable inside variable key
            time.sleep(2)  # don't hammer the mail service, mail.tm rate limits per IP

        CommonUtil.ExecLog(sModuleInfo, "Mails are received at '%s' after waiting for %d seconds" % (var_email, int(time.time()-start)), 1)
        return sr.Set_Shared_Variables(var_variable, res)   # saved in shared variable inside variable key

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def random_email_delete(data_set):

    """
    usage: This action allows you to delete email which are created using our random email generator action
    dataset :
        address | input parameter | address
        random email delete | common action | random email delete

    return : return True/False
    note: address is the random email ,result will be the variable name to store
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_email = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "address" == left:
               var_email = right.strip()

        if var_email is None:
            CommonUtil.ExecLog(sModuleInfo, "Please provide email address", 3)
            return "zeuz_failed"
        mail_fac = sr.Get_Shared_Variables("random_email_factory")
        if isinstance(var_email,str):
            var_email = eval(var_email)
        res = mail_fac.deleteMailBox(var_email)

        if res:
            CommonUtil.ExecLog(sModuleInfo, "'%s' is deleted" % (var_email), 1)
            return "passed"
        else:
            CommonUtil.ExecLog(sModuleInfo, "'%s' can not be deleted" % (var_email), 1)
            return "zeuz_failed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def upload_attachment_to_testcase(data_set):
    """
    usage: This action allows you to upload attachments  to a testcase id
    dataset :
        id                  | input parameter | TEST-0151
        attachment path     | input parameter | path
        upload attachment to testcase | common action | result

    return : return True/False
    note: id will be the testcase id , attachment path will be the path of that attachment ,result will be the variable name to store
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_id = None
        var_path = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "id" == left:
               var_id = right.strip()
            if "attachment path" == left:
               var_path = CommonUtil.path_parser(right)

        if var_id is None:
            var_id = CommonUtil.current_tc_no
            CommonUtil.ExecLog(sModuleInfo, f"Testcase id is set to {var_id}", 1)
        if var_path is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment path ", 3)
            return "zeuz_failed"
        headers = RequestFormatter.add_api_key_to_headers({})
        res = RequestFormatter.request("post",
            RequestFormatter.form_uri("test_case_file_upload/"),
            files={"file": open(var_path, 'rb')},
            data={"file_upload_tc": var_id},
            verify=False,
            **headers)

        CommonUtil.ExecLog(sModuleInfo, "Attachment was uploaded to TEST-%s" % var_id, 1)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def download_attachment_from_testcase(data_set):
    """
    usage: This action allows you to download attachments  from a testcase id
    dataset :
        id                  | input parameter | TEST-0151
        attachment name     | input parameter | name
        path to save        | optional parameter | path
        download_attachment_from_testcase | common action | download_attachment_from_testcase

    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_id = None
        var_name = None
        var_path = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "test id" == left:
               var_id = right.strip()
            if "attachment name" == left:
               var_name = right.strip()
            if "download folder" == left:
               var_path = CommonUtil.path_parser(right)

        if var_id is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert testcase id ", 3)
            return "zeuz_failed"
        if var_path is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment path to download ", 3)
            return "zeuz_failed"
        if var_name is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment name to download ", 3)
            return "zeuz_failed"

        headers = RequestFormatter.add_api_key_to_headers({})
        if not var_id.startswith("TEST-"):
            var_id = "TEST-" + var_id
        url = RequestFormatter.form_uri(f"static/tc_folder/{var_id}/{var_name}")
        local_filename = url.split('/')[-1]
        file_path = Path(var_path)/local_filename
        with RequestFormatter.request("get", url, stream=True, verify=False,**headers) as r:
            r.raise_for_status()
            with open(file_path, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)

        CommonUtil.ExecLog(sModuleInfo, f"Attachment '{var_name}' was downloaded from {var_id} locally as '{file_path}'", 1)
        return "passed"

    except Exception as e:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def upload_attachment_to_step(data_set):
    """
    usage: This action allows you to upload attachments  to a testcase id
    dataset :
        id                  | input parameter | 14
        attachment path     | input parameter | path
        upload attachment to step | common action | result

    return : return True/False
    note: id will be the step id , attachment path will be the path of that attachment ,result will be the variable name to store
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_id = None
        var_path = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "id" == left:
               var_id = right.strip()
            if "attachment path" == left:
               var_path = CommonUtil.path_parser(right)

        if var_id is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert step id ", 3)
            return "zeuz_failed"
        if var_path is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment path ", 3)
            return "zeuz_failed"
        headers = RequestFormatter.add_api_key_to_headers({})
        res = RequestFormatter.request("post",
            RequestFormatter.form_uri("step_file_upload/"),
            files={"file": open(var_path,'rb')},
            data={"file_upload_step": var_id, },
            verify=False,
            **headers)

        CommonUtil.ExecLog(sModuleInfo, "Attachment was uploaded to STEP-%s" % var_id, 1)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def download_attachment_from_step(data_set):
    """
    usage: This action allows you to download attachments  from a testcase id
    dataset :
        id                  | input parameter | 14
        attachment name     | input parameter | name
        path to save        | optional parameter | path
        download attachment from_step | common action | result

    return : return True/False
    note: id will be the testcase id , attachment name will be the name of that attachment ,result will be the variable name to store
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_id = None
        var_name = None
        var_path = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "id" == left:
               var_id = right.strip()
            if "attachment name" == left:
               var_name = right.strip()
            if "download folder" == left:
               var_path = CommonUtil.path_parser(right)

        if var_id is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert testcase id ", 3)
            return "zeuz_failed"
        if var_path is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment path to download ", 3)
            return "zeuz_failed"
        if var_name is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment name to download ", 3)
            return "zeuz_failed"

        headers = RequestFormatter.add_api_key_to_headers({})
        url = RequestFormatter.form_uri(f"static/step_folder/{var_id}/{var_name}")
        local_filename = url.split('/')[-1]
        with RequestFormatter.request("get", url, stream=True, verify=False,**headers) as r:
            r.raise_for_status()
            with open(var_path+'/'+local_filename, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)

        CommonUtil.ExecLog(sModuleInfo, "Attachment '%s' was downloaded from STEP-%s" % (var_name, var_id), 1)
        return "passed"

    except Exception as e:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def upload_attachment_to_global(data_set):
    """
    usage: This action allows you to upload attachments  to a testcase id
    dataset :
        attachment path     | input parameter | path
        upload attachment to global | common action | result

    return : return True/False
    note: attachment path will be the path of that attachment ,result will be the variable name to store
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_path = None
        replace = False
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "attachment path" == left:
               var_path = CommonUtil.path_parser(right)
            if "replace" == left:
                replace = right.lower().strip() == "true"

        if var_path is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment path ", 3)
            return "zeuz_failed"

        headers = RequestFormatter.add_api_key_to_headers({})
        res = RequestFormatter.request("post",
            RequestFormatter.form_uri("global_file_upload/"),
            files={"file": open(var_path,'rb')},
            verify=False,
            data={"replace": replace},
            **headers)


        CommonUtil.ExecLog(sModuleInfo, "Attachment was uploaded to Global Attachmetns", 1)
        return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def download_attachment_from_global(data_set):
    """
    usage: This action allows you to download attachments  from a testcase id
    dataset :
        path to save        | optional parameter | path
        download attachment from global | common action | attachment name

    return : return True/False
    note:  attachment name will be the name of that attachment ,result will be the variable name to store
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        var_name = None
        var_path = sr.Get_Shared_Variables("zeuz_download_folder")
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "path to save" == left:
               var_path = CommonUtil.path_parser(right)
            if "download attachment from global"==left:
                var_name=right.strip()
        if var_path is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment path to download ", 3)
            return "zeuz_failed"
        if var_name is None:
            CommonUtil.ExecLog(sModuleInfo, "Please insert attachment name to download ", 3)
            return "zeuz_failed"

        headers = RequestFormatter.add_api_key_to_headers({})
        url = RequestFormatter.form_uri(f"static/global_folder/{var_name}")
        local_filename = url.split('/')[-1]
        with RequestFormatter.request("get", url, stream=True, verify=False,**headers) as r:
            r.raise_for_status()
            with open(var_path+'/'+local_filename, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)

        CommonUtil.ExecLog(sModuleInfo, "Attachment '%s' was downloaded from Global Attachments" % var_name, 1)
        return "passed"

    except Exception as e:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def compare_item_occurrence(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        parentpath = None
        childpath = None
        attr_dict = {}
        selector = None
        for left, middle, right in data_set:
            left = left.lower().strip()
            middle = middle.lower().strip()
            right = right.strip()
            if "base file" == left:
                parentpath = CommonUtil.path_parser(right)
            elif "files to be compared" == left:
                childpath = CommonUtil.path_parser(right)
            elif "selector" == left:
                selector = right
            elif "class" == left or "id" == left:
                attr_dict[left] = right

        with open(parentpath) as pf:
            p_soup = BeautifulSoup(pf, 'html.parser')

        with open(childpath) as cf:
            c_soup = BeautifulSoup(cf, 'html.parser')
        p_total = len(p_soup.find_all(selector, attr_dict))
        c_total = len(c_soup.find_all(selector, attr_dict))
        if p_total == c_total:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Parent File has %s occurrence and Child file has %s occurrence , So they are Matched!!!" % (
                p_total, c_total),
                1,
            )
            return "passed"

        else:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Parent File has %s occurrence and Child file has %s occurrence , So they  are not Matched!!!" % (
                p_total, c_total),
                3,
            )
            return "zeuz_failed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def compare_text_and_font(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        parentpath = None
        childpath = None
        attr_dict = {}
        text = None
        attr = None
        partial_text = False
        for left, middle, right in data_set:
            left = left.lower().strip()
            middle = middle.lower().strip()
            right = right
            if "base file" == left:
                parentpath = CommonUtil.path_parser(right)
            elif "files to be compared" == left:
                childpath = CommonUtil.path_parser(right)
            elif "text" == left:
                text = right
            elif "attr" == left:
                attr = right

        with open(parentpath) as pf:
            p_soup = BeautifulSoup(pf, 'html.parser')

        with open(childpath) as cf:
            c_soup = BeautifulSoup(cf, 'html.parser')

        if attr != None:
            p_bold = p_soup.select(attr)
            p_texts = list(map(lambda tag: tag.text, p_bold))
            c_bold = p_soup.select(attr)
            c_texts = list(map(lambda tag: tag.text, c_bold))
            if any(text in s for s in p_texts):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Parent File has this Bold Text -> '%s'" % (
                        text),
                    1,
                )
                if any(text in s for s in c_texts):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Child File has this Bold Text ->'%s'" % (
                            text),
                        1,
                    )
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Parent File and Child File are matched based On this Bold Text -> %s" % (
                            text),
                        1,
                    )
                    return "passed"
                else:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Child File doesn't have  this Bold Text ->'%s'" % (
                            text),
                        1,
                    )
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Parent File and Child File aren't Matched based on this Bold Text -> %s" % (
                            text),
                        3,
                    )
                    return "zeuz_failed"
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Parent File doesn't have this Bold Text -> '%s'" % (
                        text),
                    3,
                )
                return "zeuz_failed"

        else:
            p_texts = p_soup.findAll(text=re.compile(text))
            c_texts = c_soup.findAll(text=re.compile(text))
            if any(text == s for s in list(p_texts)):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Parent File has this Text -> '%s'" % (
                        text),
                    1,
                )
                if  any(text == s for s in c_texts):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Child File has this Text -> '%s'" % (
                            text),
                        1,
                    )
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Parent File and Child File are matched based On this Text -> %s" % (
                            text),
                        1,
                    )
                    return "passed"
                else:
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Child File doesn't have  this Text ->'%s'" % (
                            text),
                        1,
                    )
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "Parent File and Child File aren't Matched based on this Text -> %s" % (
                            text),
                        3,
                    )
                    return "zeuz_failed"


            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Parent File doesn't have this Text -> '%s'" % (
                        text),
                    3,
                )
                return "zeuz_failed"


    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def compare_identifiers_content(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        parentpath = None
        childpath = None
        attr = None
        exclude=None
        content=None
        step_result=None
        for left, middle, right in data_set:
            left = left.lower().strip()
            middle = middle.lower().strip()
            right = right
            if "base file" == left:
                parentpath = CommonUtil.path_parser(right)
            elif "files to be compared" == left:
                childpath = CommonUtil.path_parser(right)
            elif "attr" == left:
                attr = right
            elif "exclude" == left:
                exclude = right
            elif "content" == left:
                content = right
            elif "end result" == left:
                step_result = right

        with open(parentpath) as pf:
            p_soup = BeautifulSoup(pf, 'html.parser')

        with open(childpath) as cf:
            c_soup = BeautifulSoup(cf, 'html.parser')

        p_soup=BeautifulSoup(transform(str(p_soup)))
        c_soup=BeautifulSoup(transform(str(c_soup)))

        if attr is not None:
            p_all_bold = p_soup.select(attr)
            c_all_bold = c_soup.select(attr)
            p_texts = list(set(list(map(lambda tag: tag.text, p_all_bold))))
            c_texts = list(set(list(map(lambda tag: tag.text, c_all_bold))))

            if exclude is not None:
                p_exclude=p_soup.select(exclude)
                c_exclude=c_soup.select(exclude)
                p_exclude_texts = list(set(list(map(lambda tag: tag.text, p_exclude))))
                c_exclude_texts = list(set(list(map(lambda tag: tag.text, c_exclude))))
                p_texts=[d for d in p_texts if d not in p_exclude_texts]
                c_texts=[d for d in c_texts if d not in c_exclude_texts]

            temp = []
            for index in range(len(p_texts)):
                text_list=p_texts[index].split('\n')
                text_list=list(filter(lambda x: x != "" and x!="(" and x!=")", text_list))
                # matched_text.pop(index)
                temp+=text_list
            p_texts=temp
            temp=[]
            for index in range(len(c_texts)):
                text_list=c_texts[index].split('\n')
                text_list=list(filter(lambda x: x != "" and x!="(" and x!=")", text_list))
                # not_matched_text.pop(index)
                temp+=text_list
            c_texts=temp


            if content=='text':
                p_texts = [d for d in p_texts if d.replace('(','').replace(')','').replace('$','').replace('=','').replace(',', '').isnumeric()==False]
                c_texts = [d for d in c_texts if d.replace('(','').replace(')','').replace('$','').replace('=','').replace(',', '').isnumeric()==False]
            elif content=="numeric" or content=="number":
                p_texts = [d for d in p_texts if d.replace(',', '').isnumeric()]
                c_texts = [d for d in c_texts if d.replace(',', '').isnumeric()]

            matched_text=[d for d in c_texts if d  in p_texts]
            p_not_matched_text = [d for d in c_texts if d not in p_texts]
            c_not_matched_text = [d for d in p_texts if d not in c_texts]

            matched_text=list(set(matched_text))
            p_not_matched_text=list(set(p_not_matched_text))
            c_not_matched_text=list(set(c_not_matched_text))
            CommonUtil.ExecLog(
                sModuleInfo,
            "Matched found : %s" % (
                            str(len(matched_text))),
                        1,
                    )
            if step_result!="pass":
                CommonUtil.ExecLog(
                    sModuleInfo,
                "Text Not Matched : %s" % (
                                str(len(p_not_matched_text)+len(c_not_matched_text))),
                            3,
                        )
                if(len(p_not_matched_text)>0):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                    "Not Matched Text in base file : %s" %
                    (str(', '.join(p_not_matched_text))),
                                3,
                            )
                if(len(c_not_matched_text)>0):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                    "Not Matched Text in compared file : %s" %
                    (str(', '.join(c_not_matched_text))),
                                3,
                            )
                    return "zeuz_failed"
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                "Text Not Matched : %s" % (
                                str(len(p_not_matched_text)+len(c_not_matched_text))),
                            1,
                        )
                if(len(p_not_matched_text)>0):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                    "Not Matched Text in base file : %s" %
                    (str(', '.join(p_not_matched_text))),
                                1,
                            )
                if(len(c_not_matched_text)>0):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                    "Not Matched Text in compared file : %s" %
                    (str(', '.join(c_not_matched_text))),
                                1,
                            )

            return "passed"
        else:
            CommonUtil.ExecLog(
                sModuleInfo,
                "attr parameter must need to compare",
                3
            )
            return "zeuz_failed"



    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def compare_file(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        parentpath = None
        childpath = None
        exclude = None
        attr = "body"
        step_result = None
        for left, middle, right in data_set:
            left = left.lower().strip()
            middle = middle.lower().strip()
            right = right
            if "base file" == left:
                parentpath = CommonUtil.path_parser(right)
            elif "files to be compared" == left:
                childpath = CommonUtil.path_parser(right)
            elif "exclude" == left:
                exclude = right
            elif "end result" == left:
                step_result = right

        with open(parentpath) as pf:
            p_soup = BeautifulSoup(pf, 'html.parser')

        with open(childpath) as cf:
            c_soup = BeautifulSoup(cf, 'html.parser')

        p_soup = BeautifulSoup(transform(str(p_soup)))
        c_soup = BeautifulSoup(transform(str(c_soup)))

        p_all_bold = p_soup.select(attr)
        c_all_bold = c_soup.select(attr)
        p_texts = list(set(list(map(lambda tag: tag.text, p_all_bold))))
        c_texts = list(set(list(map(lambda tag: tag.text, c_all_bold))))

        if exclude is not None:
            p_exclude = p_soup.select(exclude)
            c_exclude = c_soup.select(exclude)
            p_exclude_texts = list(set(list(map(lambda tag: tag.text, p_exclude))))
            c_exclude_texts = list(set(list(map(lambda tag: tag.text, c_exclude))))
            p_texts = [d for d in p_texts if d not in p_exclude_texts]
            c_texts = [d for d in c_texts if d not in c_exclude_texts]

        temp = []
        for index in range(len(p_texts)):
            text_list = p_texts[index].split('\n')
            text_list = list(filter(lambda x: x != "" and x != "(" and x != ")", text_list))
            # matched_text.pop(index)
            temp += text_list
        p_texts = temp
        temp = []
        for index in range(len(c_texts)):
            text_list = c_texts[index].split('\n')
            text_list = list(filter(lambda x: x != "" and x != "(" and x != ")", text_list))
            # not_matched_text.pop(index)
            temp += text_list
        c_texts = temp


        p_texts = [d.replace('(', '').replace(')', '').replace('$', '').replace('=', '').replace(',','') for d in p_texts]
        c_texts = [d.replace('(', '').replace(')', '').replace('$', '').replace('=', '').replace(',','') for d in c_texts]

        matched_text = [d for d in c_texts if d in p_texts]
        p_not_matched_text = [d for d in c_texts if d not in p_texts]
        c_not_matched_text = [d for d in p_texts if d not in c_texts]

        matched_text = list(set(matched_text))
        p_not_matched_text = list(set(p_not_matched_text))
        c_not_matched_text = list(set(c_not_matched_text))

        CommonUtil.ExecLog(
                sModuleInfo,
            "Matched found : %s" % (
                            str(len(matched_text))),
                        1,
                    )
        if step_result != "pass":
            CommonUtil.ExecLog(
                    sModuleInfo,
                "Text Not Matched : %s" % (
                                str(len(p_not_matched_text)+len(c_not_matched_text))),
                            3,
                        )
            if len(p_not_matched_text)>0 or len(c_not_matched_text)>0:
                if(len(p_not_matched_text)>0):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                    "Not Matched Text in base file : \n" ,
                                3,
                            )
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        '\n'.join(p_not_matched_text),
                        3,
                    )

                if(len(c_not_matched_text)>0):
                    CommonUtil.ExecLog(sModuleInfo, "Not Matched Text in compared file :\n", 3)
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        '\n'.join(c_not_matched_text),
                        3,
                    )

                CommonUtil.ExecLog(
                    sModuleInfo,
                "Processing a file to show the changes ..." ,

                            1,
                        )
                date = datetime.datetime.now(). strftime("%Y_%m_%d_%I_%M_%S_%p")
                # f1 = open(parentpath).readlines()
                # f2 = open(childpath).readlines()
                # diff_html = difflib.HtmlDiff().make_file(f1, f2)



                f1 = open(parentpath).read()
                f2 = open(childpath).read()
                diff_html = diff(f1, f2)
                tags=BeautifulSoup(diff_html,'html.parser')
                ins_tag=tags.ins
                ins_tag['style']="color:green"
                # diff_html = difflib.HtmlDiff().make_file(f1,f2)
                test_case = ConfigModule.get_config_value("sectionOne", "test_case", temp_config)
                test_case_folder = ConfigModule.get_config_value("sectionOne", "test_case_folder", temp_config)
                head_parent, tail_parent = os.path.split(parentpath)
                head_child, tail_child = os.path.split(childpath)
                with open(test_case_folder + os.sep + f"{test_case}_{tail_parent}_{tail_child}_{date}_(Compare file).html", "w") as f:
                    f.write(diff_html)

                return "zeuz_failed"
        else:
            if (len(p_not_matched_text) > 0):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Not Matched Text in base file : \n",
                    1,
                )
                CommonUtil.ExecLog(
                    sModuleInfo,
                    '\n'.join(p_not_matched_text),
                    1,
                )

            if (len(c_not_matched_text) > 0):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Not Matched Text in compared file : \n",
                    1,
                )
                CommonUtil.ExecLog(
                    sModuleInfo,
                    '\n'.join(c_not_matched_text),
                    1,
                )

                CommonUtil.ExecLog(
                    sModuleInfo,
                "Processing a file to show the changes ..." ,

                            1,
                        )
                date = datetime.datetime.now().strftime("%Y_%m_%d_%I_%M_%S_%p")
                test_case_folder = ConfigModule.get_config_value("sectionOne", "test_case_folder", temp_config)
                test_case = ConfigModule.get_config_value("sectionOne", "test_case", temp_config)
                # f1 = open(parentpath).readlines()
                # f2 = open(childpath).readlines()
                # diff_html = difflib.HtmlDiff().make_file(f1, f2)



                f1 = open(parentpath).read()
                f2 = open(childpath).read()
                diff_html = diff(f1, f2)
                tags=BeautifulSoup(diff_html,'html.parser')
                for tag in tags.findAll('ins'):
                    tag['style'] = "color: green;"
                for tag in tags.findAll('del'):
                    tag['style'] = "color: red;"

                head_parent, tail_parent = os.path.split(parentpath)
                head_child, tail_child = os.path.split(childpath)
                with open(test_case_folder + os.sep + f"{test_case}_{tail_parent}_{tail_child}_{date}_(Compare file).html", "w") as f:
                    f.write(str(tags))



            return "passed"



    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def compare_file_with_tag(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        parentpath = None
        childpath = None
        exclude=None
        attr=None
        step_result=None
        for left, middle, right in data_set:
            left = left.lower().strip()
            middle = middle.lower().strip()
            right = right
            if "base file" == left:
                parentpath = CommonUtil.path_parser(right)
            elif "files to be compared" == left:
                childpath = CommonUtil.path_parser(right)
            elif "attr" == left:
                attr = right
            elif "end result" == left:
                step_result = right

        if attr is None:
            compared_list = ["", ""]
            text = [[], []]
            files = []
            soups = []
            files_list = [parentpath, childpath]
            i = 0
            for file in files_list:
                files.append(open(file, "r").read())
                soups.append(BeautifulSoup(files[i], 'xml'))
                for tag_text in soups[i].find_all():
                    text[i].append(''.join(str(tag_text.text)))
                    compared_list[i] += '\n' + str(tag_text.text)
                i += 1

            result = ""
            for first_string, second_string in zip(text[0], text[1]):
                d = difflib.Differ()
                diff = d.compare(first_string.splitlines(), second_string.splitlines())
                result += '\n'.join(diff)

            # f1 = open(files_list[0]).read()
            # f2 = open(files_list[0]).read()

                # diff_html = html_diff.diff('\n'.join(text[0]), '\n'.join(text[1]))

            CommonUtil.ExecLog(
                sModuleInfo,
                f"Here is the changes:\n {result}",
                1,
            )

            f1 = open(parentpath).readlines()
            f2 = open(childpath).readlines()
            diff_html = difflib.HtmlDiff().make_file(f1, f2)
            CommonUtil.ExecLog(
                sModuleInfo,
                "Processing a file to show the changes ...",

                1,
            )
            date = datetime.datetime.now().strftime("%Y_%m_%d_%I_%M_%S_%p")
            test_case_folder = ConfigModule.get_config_value("sectionOne", "test_case_folder", temp_config)
            test_case = ConfigModule.get_config_value("sectionOne", "test_case", temp_config)
            head_parent, tail_parent = os.path.split(parentpath)
            head_child, tail_child = os.path.split(childpath)
            with open(test_case_folder+os.sep+f"{test_case}_{tail_parent}_{tail_child}_{date}_(Compare file with tag).html", "w") as f:
                f.write(diff_html)



            return "passed"

        else:
            compared_list = ["", ""]
            text = [[], []]
            files = []
            soups = []
            files_list = [parentpath, childpath]
            i = 0
            for file in files_list:
                files.append(open(file, "r").read())
                soups.append(BeautifulSoup(files[i], 'xml'))
                for tag_text in soups[i].find_all([attr]+[f"{attr}:"+str(tag.name) for tag in soups[i].find_all() if attr in str(tag)]):
                    text[i].append(''.join(str(tag_text)))
                    compared_list[i] += '\n' + str(tag_text)
                i += 1

            result = ""
            for first_string, second_string in zip(text[0], text[1]):
                d = difflib.Differ()
                diff = d.compare(first_string.splitlines(), second_string.splitlines())
                result += '\n'.join(diff)

            # f1 = open(files_list[0]).read()
            # f2 = open(files_list[0]).read()

                # diff_html = html_diff.diff('\n'.join(text[0]), '\n'.join(text[1]))

            CommonUtil.ExecLog(
                sModuleInfo,
                f"Here is the changes:\n {result}",
                1,
            )

            CommonUtil.ExecLog(
                sModuleInfo,
                "Processing a file to show the changes ...",

                1,
            )
            date = datetime.datetime.now().strftime("%Y_%m_%d_%I_%M_%S_%p")
            test_case_folder = ConfigModule.get_config_value("sectionOne", "test_case_folder", temp_config)
            test_case = ConfigModule.get_config_value("sectionOne", "test_case", temp_config)
            head_parent, tail_parent = os.path.split(parentpath)
            head_child, tail_child = os.path.split(childpath)
            with open(test_case_folder+os.sep+f"{test_case}_{tail_parent}_{tail_child}_{date}_(Compare file with tag).html", "w") as f:
                f.write(result)
            return "passed"

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def extract_text_from_pdf(data_set):
    """
    usage: This action allows you to create a text file from the contents of a PDF
    input pdf             | input parameter    | %|input.pdf|%
    output variable       | output parameter   | variable_name
    output txt            | optional parameter | output_filename.txt
    extract text from pdf | common action      | extract text from pdf
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        pdf_path, var_name, txt_path = "", "", ""
        for left, mid, right in data_set:
            left = left.strip().lower()
            right = right.strip()
            if "input pdf" == left:
               pdf_path = CommonUtil.path_parser(right)
            if "output variable" == left:
               var_name = right
            if "output text file" == left:
                txt_path = CommonUtil.path_parser(right)

        if not pdf_path:
            CommonUtil.ExecLog(sModuleInfo, "Please provide the file-path of the pdf", 3)
            return "zeuz_failed"
        if not var_name:
            CommonUtil.ExecLog(sModuleInfo, "Please provide variable name to store results", 3)
            return "zeuz_failed"

        pdf_dir = Path(os.path.abspath(__file__).split("Framework")[0])/"Apps"/"pdf"
        poppler_dir = pdf_dir/"poppler"

        if not os.path.isdir(poppler_dir):
            CommonUtil.ExecLog(sModuleInfo, "Installing Poppler. it may take few minutes...", 1)
            import zipfile, requests
            if not os.path.isdir(pdf_dir):
                os.makedirs(pdf_dir)
            zip_url = "https://github.com/AutomationSolutionz/InstallerHelperFiles/raw/master/Windows/poppler_win.zip"
            response = requests.get(zip_url, stream=True, verify=False)
            chunk_size = 4096
            with open(pdf_dir / "poppler.zip", 'wb') as file:
                for data in response.iter_content(chunk_size):
                    file.write(data)
            z = zipfile.ZipFile(pdf_dir/"poppler.zip")
            z.extractall(pdf_dir)
            z.close()
            os.unlink(pdf_dir/"poppler.zip")

        if not txt_path:
            CommonUtil.ExecLog(sModuleInfo, "Trying to extract text from %s" % pdf_path, 1)
            txt_path = str(pdf_dir/"poppler_output.txt")
            cmd = '"' + str(poppler_dir/"pdftotext.exe") + '" -layout "' + pdf_path + '" "' + txt_path +'"'
            subprocess.run(cmd)
            with open(txt_path) as file:
                var_value = file.read()
            os.unlink(txt_path)
        else:
            cmd = '"' + str(poppler_dir/"pdftotext.exe") + '" -layout "' + pdf_path + '" "' + txt_path + '"'
            CommonUtil.ExecLog(sModuleInfo, "Trying to extract text from %s to %s" % (pdf_path, txt_path), 1)
            subprocess.run(cmd)
            with open(txt_path) as file:
                var_value = file.read()

        return sr.Set_Shared_Variables(var_name, var_value, pretty=True)

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def search_text_and_font(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        filepath = None
        text = None
        attr = None
        partial_text=False
        for left, middle, right in data_set:
            left = left.lower().strip()
            middle = middle.lower().strip()
            right = right
            if "file path" == left:
                filepath = CommonUtil.path_parser(right)
            elif "text" == left:
                text = right.strip()
            elif "*text" ==left:
                text = right.strip()
                partial_text=True
            elif "attr" == left:
                attr = right

        with open(filepath) as pf:
            p_soup = BeautifulSoup(pf, 'html.parser')


        if attr != None:
            p_bold = p_soup.select(attr)
            p_texts = list(map(lambda tag: tag.text, p_bold))
            if partial_text:
                if any(text in s.strip() for s in p_texts):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "File has this colored Partial Text -> '%s'" % (
                            text),
                        1,
                    )
                    return "passed"
            else:
                if any(text == s.strip() for s in p_texts):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "File has this colored Exact Text -> '%s'" % (
                            text),
                        1,
                    )
                    return "passed"

        else:
            p_texts = p_soup.findAll(text=re.compile(text))
            if partial_text:
                if any(text in s.strip() for s in p_texts):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "File has this Partial Text -> '%s'" % (
                            text),
                        1,
                    )
                    return "passed"
            else:
                if any(text == s.strip() for s in list(p_texts)):
                    CommonUtil.ExecLog(
                        sModuleInfo,
                        "File has this Exact Text -> '%s'" % (
                            text),
                        1,
                    )
                    return "passed"
        CommonUtil.ExecLog(
            sModuleInfo,
            "File has not   Text -> '%s'" % (
                text),
            3,
        )

        return "zeuz_failed"


    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def disable_showing_value(data_set):
    """
    This action will prevent to show log of declared variables
    Example 1:
    Field                        Sub Field              Value
    disable showing value step   common action          ['variables_to_hide1','variables_to_hide2]
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        zeuz_disable_var_print = []
        for left, middle, right in data_set:
            left = left.lower().strip()
            if left == "disable showing value":
                zeuz_disable_var_print = right.split(",")
                zeuz_disable_var_print = [v.strip() for v in zeuz_disable_var_print]
                hidden_var = dict()
                for each_var in zeuz_disable_var_print:
                    if sr.Test_Shared_Variables(each_var):
                        hidden_var[each_var] = sr.Get_Shared_Variables(each_var)
                    else:
                        hidden_var[each_var] = None
                CommonUtil.zeuz_disable_var_print = hidden_var
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def disable_step(data_set):
    """
    This action will disable some steps
    Example 1:
    Field                        Sub Field              Value
    steps                        input parameter        1,2,3-6
    disable step                 common action          disable step
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        steps = []
        step_value = ""
        for left, middle, right in data_set:
            left = left.lower().strip()
            if "steps" == left:
                step_value = right.replace(" ", "")

        splitted = str(step_value).strip().split(",")
        for each in splitted:
            try:
                if "-" in each:
                    start, end = each.replace(" ", "").split("-")
                    for i in range(int(start), int(end) + 1):
                        steps.append(i)
                else:
                    string = each.strip()
                    steps.append(int(string))
            except:
                pass
        if len(steps) == 0:
            CommonUtil.ExecLog(sModuleInfo, "All steps have been enabled", 1)
        else:
            CommonUtil.ExecLog(sModuleInfo, "%s steps have been disabled" % steps, 1)
            CommonUtil.disabled_step += steps

        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def extract_text_from_scanned_pdf(data_set):
    """
    This function reads the text from a scanned pdf and saves it into a variable

    Args:
        data_set:
            ------------------------------------------------------------------------------------------------------------
            |pdf    		    |path		    |~/path/to/document.pdf
            |poppler	    	|path		    |~/path/to/poppler (C:/ZeuZ_Programs/poppler-22.01.0/Library/bin/)
            |tesseract   		|path		    |~/path/to/tesseract (C:/ZeuZ_Programs/Tesseract-OCR/tesseract.exe/)
            |read scanned pdf	|common action	| variable_name
            ------------------------------------------------------------------------------------------------------------

    Return:
        `passed` if success
        `zeuz_failed` if fails
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        from pytesseract import pytesseract
        from pdf2image import convert_from_path

        pdf_file_path = ""
        poppler_path = Path(os.environ["PROGRAMFILES"]) / "poppler-22.01.0" / "Library" / "bin"
        tesseract_path = Path(os.environ["PROGRAMFILES"]) / "Tessaract-OCR" / "tesseract.exe"
        var_name = ""
        full_pdf_text = []

        for left, mid, right in data_set:
            if mid.strip().lower() == "path":
                if left.strip().lower() == "pdf":
                    pdf_file_path = CommonUtil.path_parser(right.strip())

                elif left.strip().lower() == "poppler":
                    poppler_path = CommonUtil.path_parser(right.strip())

                elif left.strip().lower() == "tesseract":
                    tesseract_path = CommonUtil.path_parser(right.strip())

            elif left.strip().lower() == "read scanned pdf":
                var_name = right.strip()

        pytesseract.tesseract_cmd = tesseract_path
        pages = convert_from_path(pdf_file_path, 500, poppler_path=poppler_path)
        for page in pages:
            texts = pytesseract.image_to_string(page)
            full_pdf_text.append(texts)

        return sr.Set_Shared_Variables(var_name, full_pdf_text)

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def authenticator_code_generator(data_set):
    """
    This function reads the authenticator secret code and generate tfa code in every 30 sec

    Args:
        data_set:
            ------------------------------------------------------------------------------
            |app_name   		            |path		    | %|os.environ["AUTH_CODE"]|%
            |authenticator code generator	|common action	| variable_name
            ------------------------------------------------------------------------------
    Return:
        `passed` if success
        `zeuz_failed` if fails
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        var_name = app_name = secret_code = ""

        for left, mid, right in data_set:
            if mid.strip().lower() == "input parameter":
                app_name = left.strip()
                secret_code = right.strip()
            elif left.strip().lower() == "authenticator code generator":
                var_name = right.strip()

        if "" in (app_name, secret_code):
            CommonUtil.ExecLog(sModuleInfo, "Please provide the app name and authenticator secret key", 3)
            return "zeuz_failed"

        app_dir = Path(os.path.abspath(__file__).split("Framework")[0])/"Apps"/"Authenticator"
        csv_path = app_dir/"gauth.csv"
        with open(csv_path,"w") as file:
            file.write(app_name + ":" + secret_code)

        if platform.system() == "Windows":
            cmd = str(app_dir)
            cmd = f'{cmd[:2]} && cd "{cmd}" && gauth.exe -csv'
        elif platform.system() == "Darwin":
            cmd = str(app_dir/"gauth.mac")
        else:
            cmd = str(app_dir/"gauth.lin")

        CommonUtil.ExecLog(sModuleInfo, f"Running the following command:\n{cmd}", 1)
        # output = os.system(cmd)
        output = subprocess.check_output(cmd, shell=True, encoding="utf-8").strip()
        CommonUtil.ExecLog(sModuleInfo, f"Captured following output:\n{output}", 1)

        return sr.Set_Shared_Variables(var_name, output.split(",")[-4])

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_read(data_set):
    """
    This function reads data from datastore

    Args:
        data_set:
            ------------------------------------------------------------------------------
                table name       | input parameter    | xyz
                where            | input parameter    | $col1 = 'Hello' AND name = 'Mini'
                columns          | optional parameter | name, age
                data store: read | common action      | variable_name_to_save_data_to
            ------------------------------------------------------------------------------
    Return:
        `list of datastore` if success
        `zeuz_failed` if fails
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        test_id = None
        node_id = sr.Get_Shared_Variables("node_id") or None
        action_no = CommonUtil.current_action_no
        step_no = CommonUtil.current_step_no
        if sr.Test_Shared_Variables("zeuz_current_tc"):
            current_tc = sr.Get_Shared_Variables("zeuz_current_tc")
            if isinstance(current_tc, dict) and "testcase_no" in current_tc:
                test_id = current_tc["testcase_no"]
        table_name = columns = var_name = ""
        params = {
            "test_id": test_id,
            "node_id": node_id,
            "action_no": action_no,
            "step_no": step_no,
        }
        for left, mid, right in data_set:
            if left.strip() == "table name":
                table_name = right.strip()
                params["table_name"] = table_name
            if left.strip() == "where":
                q = right.strip()
                logic = []
                for s in q.split(" "):
                    if s == "and":
                        logic.append("and")
                    elif s == "or":
                        logic.append("or")
                q = right.strip()
                q = re.sub(r"\band\b", ",", q)
                q = re.sub(r"\bor\b", ",", q)
                temp = q.split(",")
                t = temp[0].split("=")
                params["and_" + t[0].strip()] = [t[1].strip()]
                i = 1
                j = 0
                for s in temp[1:]:
                    if logic[j] == "and":
                        t = temp[i].split("=")
                        if "and_" + t[0].strip() not in params:
                            params["and_" + t[0].strip()] = [t[1].strip()]
                        else:
                            params["and_" + t[0].strip()].append(t[1].strip())
                        i += 1
                        j += 1
                    elif logic[j] == "or":
                        t = temp[i].split("=")
                        if "or_" + t[0].strip() not in params:
                            params["or_" + t[0].strip()] = [t[1].strip()]
                        else:
                            params["or_" + t[0].strip()].append(t[1].strip())
                        i += 1
                        j += 1
            if mid.strip() == "action":
                var_name = right.strip()

        headers = RequestFormatter.add_api_key_to_headers({})
        headers["headers"]["content-type"] = "application/json"
        headers["headers"]["X-API-KEY"] = ConfigModule.get_config_value("Authentication", "api-key")

        res = RequestFormatter.request(
            "get",
            RequestFormatter.form_uri("data_store/data_store/custom_operation/"),
            params=json.dumps(params),
            verify=False,
            **headers,
        )

        if res.status_code == 200:
            response_json = json.loads(res.text)
            response_json = response_json["data"]
            return sr.Set_Shared_Variables(var_name, response_json, pretty=True)
        return "zeuz_failed"

    except Exception:
        return "zeuz_failed"

def data_store_get_data(data_set):
    try:
        table_name = None
        columns = None
        variable_name = None
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        for left, mid, right in data_set:
            if left.lower().strip() == 'table name':
                table_name = right.strip()
            if left.lower().strip() == 'columns':
                columns = right.strip()
            if 'get data' in left.lower().strip():
                variable_name = right.strip()

        if table_name == None or variable_name == None:
            CommonUtil.ExecLog(sModuleInfo, f"Table name and Variable Name both needs to be provided", 3)
            return "zeuz failed"

        headers = RequestFormatter.add_api_key_to_headers({})
        headers['headers']['content-type'] = 'application/json'
        headers['headers']['X-API-KEY'] = ConfigModule.get_config_value("Authentication", "api-key")
        params = dict()
        params['table'] = table_name
        if columns:
            params['columns'] = columns
        res = RequestFormatter.request("get",
            RequestFormatter.form_uri('data_store/get_datastore/'),
            params=params,
            verify=False,
            **headers
        )

        if res.status_code==200:
            sr.Set_Shared_Variables(variable_name, json.loads(res.text).get('data'),pretty=True)
            return "passed"
        else:
            CommonUtil.ExecLog(sModuleInfo, f"Unable to get datastore data", 3)
            return "zeuz_failed"
    except:
        CommonUtil.Exception_Handler(sys.exc_info())
        return "zeuz_failed"

def data_store_get_stats(data_set):
    try:
        table_name = None
        variable_name = None
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        for left, mid, right in data_set:
            if left.lower().strip() == 'table name':
                table_name = right.strip()
            if 'stats' in left.lower().strip():
                variable_name = right.strip()

        if table_name == None or variable_name == None:
            CommonUtil.ExecLog(sModuleInfo, f"Table name and Variable Name both needs to be provided", 3)
            return "zeuz_failed"

        headers = RequestFormatter.add_api_key_to_headers({})
        headers['headers']['content-type'] = 'application/json'
        headers['headers']['X-API-KEY'] = ConfigModule.get_config_value("Authentication", "api-key")
        params = dict()
        params['table'] = table_name
        res = RequestFormatter.request("get",
            RequestFormatter.form_uri('data_store/get_datastore_stats/'),
            params=params,
            verify=False,
            **headers
        )

        if res.status_code==200:
            sr.Set_Shared_Variables(variable_name, json.loads(res.text).get('data'),pretty=True)
            return "passed"
        else:
            CommonUtil.ExecLog(sModuleInfo, f"Unable to get datastore data", 3)
            return "zeuz_failed"
    except:
        CommonUtil.Exception_Handler(sys.exc_info())
        return "zeuz_failed"


def data_store_write(data_set):
    """
    This function reads data from datastore

    Args:
        data_set:
            ------------------------------------------------------------------------------
                table name       | input parameter    | xyz
                where            | input parameter    | $col1 = 'Hello' AND name = 'Mini'
                columns          | optional parameter | name, age
                data             | element parameter  | column_name=Arifa
                data store: write| common action      | variable_name_to_save_data_to
            ------------------------------------------------------------------------------
    Return:
        `list of datastore` if success
        `zeuz_failed` if fails
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        test_id = None
        node_id = sr.Get_Shared_Variables("node_id") or None
        action_no = CommonUtil.current_action_no
        step_no = CommonUtil.current_step_no
        if sr.Test_Shared_Variables("zeuz_current_tc"):
            current_tc = sr.Get_Shared_Variables("zeuz_current_tc")
            if isinstance(current_tc, dict) and "testcase_no" in current_tc:
                test_id = current_tc["testcase_no"]
        table_name = columns = var_name = ""
        params = {
            "test_id": test_id,
            "node_id": node_id,
            "action_no": action_no,
            "step_no": step_no,
        }
        data = {}
        for left, mid, right in data_set:
            if left.strip() == "table name":
                table_name = right.strip()
                params["table_name"] = table_name
            if left.strip() == "where":
                q = right.strip()
                logic = []
                for s in q.split(" "):
                    if s == "and":
                        logic.append("and")
                    elif s == "or":
                        logic.append("or")
                q = right.strip()
                q = re.sub(r"\band\b", ",", q)
                q = re.sub(r"\bor\b", ",", q)
                temp = q.split(",")
                t = temp[0].split("=")
                params["and_" + t[0].strip()] = [t[1].strip()]
                i = 1
                j = 0
                for s in temp[1:]:
                    if logic[j] == "and":
                        t = temp[i].split("=")
                        if "and_" + t[0].strip() not in params:
                            params["and_" + t[0].strip()] = [t[1].strip()]
                        else:
                            params["and_" + t[0].strip()].append(t[1].strip())
                        i += 1
                        j += 1
                    elif logic[j] == "or":
                        t = temp[i].split("=")
                        if "or_" + t[0].strip() not in params:
                            params["or_" + t[0].strip()] = [t[1].strip()]
                        else:
                            params["or_" + t[0].strip()].append(t[1].strip())
                        i += 1
                        j += 1
            if left.strip() == "data":
                temp = [right.strip()]
                for t in temp:
                    tt = t.split("=", 1)
                    data[tt[0].strip()] = tt[1].strip()
            if mid.strip() == "action":
                var_name = right.strip()

        headers = RequestFormatter.add_api_key_to_headers({})
        headers["headers"]["content-type"] = "application/json"
        headers["headers"]["X-API-KEY"] = ConfigModule.get_config_value("Authentication", "api-key")

        res = requests.patch(
            RequestFormatter.form_uri("data_store/data_store/custom_operation/"),
            params=json.dumps(params),
            data=json.dumps(data),
            verify=False,
            **headers,
        )

        if res.status_code == 200:
            response_json = json.loads(res.text)
            return sr.Set_Shared_Variables(var_name, response_json, pretty=True)
        return "zeuz_failed"

    except Exception:
        return "zeuz_failed"


def data_store_overwrite(data_set):
    """
    This function overwrites on existing data. So be careful.
    Just provide raw list of list of strings.
    Args:
        data_set:
            ------------------------------------------------------------------------------
                table name              | input parameter   | table_name
                data                    | input parameter   | [[str, str, ...] , [...], .... ]
                data store: overwrite   | common action     | response_var
            ------------------------------------------------------------------------------
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        table_id = var_name = data = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if left == "table id":
                table_id = right.strip()
            if left == "data":
                data = CommonUtil.parse_value_into_object(right.strip())
            if left == "data store: overwrite":
                var_name = right.strip()

        if None in (table_id, data, var_name):
            CommonUtil.ExecLog(sModuleInfo, "table id, data and var_name is required", 3)
            return "zeuz_failed"

        data_adjusted = [[[str(row_i), str(col_i), cell] for col_i, cell in enumerate(row)] for row_i, row in enumerate(data)]
        headers = RequestFormatter.add_api_key_to_headers({})
        res = requests.post(
            RequestFormatter.form_uri(f"data_store/update_datastore/{table_id}"),
            data={
                'data': json.dumps(data_adjusted)
            },
            verify=False,
            **headers
        )
        if res.status_code == 200:
            return sr.Set_Shared_Variables(var_name, res.json())
        else:
            CommonUtil.ExecLog(sModuleInfo, "No data found to update , please check your dataset", 1)
        return "passed"

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())



def data_store_insert(data_set):
    """
    This function reads data from datastore

    Args:
        data_set:
            ------------------------------------------------------------------------------
                table name       | input parameter    | xyz
                data             | element parameter  | list
                data store: insert| common action      | variable_name_to_save_data_to
            ------------------------------------------------------------------------------
    Return:
        `list of datastore` if success
        `zeuz_failed` if fails
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        table_name = columns = var_name = ""
        params = {}
        for left, mid, right in data_set:
            if left.strip().lower() == 'table name':
                table_name = right.strip()
                params['table_name'] = table_name
            if left.strip().lower() == 'data':
                l = CommonUtil.parse_value_into_object(right.strip())

        data={
            'table_name':table_name,
            'data_list':l
        }
        headers = RequestFormatter.add_api_key_to_headers({})
        headers['headers']['content-type'] = 'application/json'
        headers['headers']['X-API-KEY'] = ConfigModule.get_config_value("Authentication", "api-key")

        res = RequestFormatter.request("post",
            RequestFormatter.form_uri('data_store/data_store/data_store_list/'),
            data=json.dumps(data),
            verify=False,
            **headers
        )
        if res.status_code == 201:
            CommonUtil.ExecLog(sModuleInfo, "data inserted successfully", 1)
            return "passed"
            # return sr.Set_Shared_Variables(var_name, json.loads(res.text),pretty=True)
        else:
            CommonUtil.ExecLog(sModuleInfo, "Cant insert , please check your dataset", 1)
            return "zeuz_failed"

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_insert_column(data_set):
    """
    This function reads data from datastore

    Args:
        data_set:
            ------------------------------------------------------------------------------
                table name       | input parameter    | xyz
                data             | element parameter  | string_content
                row              | input parameter    | row_number
                data store: insert| common action      | variable_name_to_save_data_to
            ------------------------------------------------------------------------------
    Return:
        `201 status` if success
        `zeuz_failed` if fails
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        table_name = columns = var_name = row = ""
        params = {}
        for left, mid, right in data_set:
            if left.strip() == 'table name':
                table_name = right.strip()
                params['table_name'] = table_name
            if left.strip() == 'row':
                row = right.strip()

            if left.strip() == 'data':
                l = right.strip()
            if mid.strip() == "action":
                var_name = right.strip()
        data={
            'table_name':table_name,
            'data_list':l,
            'row':row

        }
        headers = RequestFormatter.add_api_key_to_headers({})
        headers['headers']['content-type'] = 'application/json'
        headers['headers']['X-API-KEY'] = ConfigModule.get_config_value("Authentication", "api-key")

        res = requests.post(
            RequestFormatter.form_uri('data_store/data_store/data_store_insert_column/'),
            data=json.dumps(data),
            verify=False,
            **headers
        )
        if res.status_code==201:
            CommonUtil.ExecLog(sModuleInfo, "data inserted successfully", 1)
            return "passed"
            # return sr.Set_Shared_Variables(var_name, json.loads(res.text),pretty=True)
        else:
            CommonUtil.ExecLog(sModuleInfo, "Cant insert , please check your dataset", 1)
            return "zeuz_failed"

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def _ds2_headers():
    headers = RequestFormatter.add_api_key_to_headers({})
    headers["headers"]["content-type"] = "application/json"
    headers["headers"]["X-API-KEY"] = ConfigModule.get_config_value("Authentication", "api-key")
    return headers


def _ds2_url(*parts: str) -> str:
    base = "api/v2/datastore"
    path = "/".join(p.strip("/") for p in parts if p)
    return RequestFormatter.form_uri(f"{base}/{path}/" if path else f"{base}/")


def _quote_ident(name: str) -> str:
    name = name.strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_ ]{0,62}$", name):
        raise ValueError(f"Invalid identifier: {name!r}")
    return '"' + name.replace('"', '""') + '"'


def _sql_str(value) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def _where_to_sql(where: str) -> str:
    q = where.strip()
    q = re.sub(r"\$([A-Za-z_][A-Za-z0-9_ ]*)", r"\1", q)
    return q


def _rows_from_sql_result(payload: dict) -> list:
    cols = payload.get("columns") or []
    return [dict(zip(cols, row)) for row in (payload.get("rows") or [])]


def _run_sql(sql: str, write: bool = False):
    return RequestFormatter.request(
        "post",
        _ds2_url("sql"),
        data=json.dumps({"sql": sql, "write": write}),
        verify=False,
        **_ds2_headers(),
    )


def _get_table(table_name: str):
    return RequestFormatter.request(
        "get",
        _ds2_url(table_name),
        verify=False,
        **_ds2_headers(),
    )


# ── DataStore V2 actions ─────────────────────────────────────────────────────

def data_store_v2_read(data_set):
    """
    table name              | input parameter    | users
    where                   | input parameter    | status = 'active'
    columns                 | optional parameter | name, email
    data store v2: read     | common action      | result_var
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        table_name = columns = var_name = where = ""
        for left, mid, right in data_set:
            key = left.strip().lower()
            if key == "table name":
                table_name = right.strip()
            elif key == "where":
                where = right.strip()
            elif key == "columns":
                columns = right.strip()
            elif mid.strip().lower() == "action" or key == "data store v2: read":
                var_name = right.strip()

        if not table_name or not var_name:
            CommonUtil.ExecLog(sModuleInfo, "table name and variable name are required", 3)
            return "zeuz_failed"

        select_cols = "*"
        if columns:
            select_cols = ", ".join(_quote_ident(c.strip()) for c in columns.split(",") if c.strip())

        sql = f"SELECT {select_cols} FROM {_quote_ident(table_name)}"
        if where:
            sql += f" WHERE {_where_to_sql(where)}"

        res = _run_sql(sql, write=False)
        if res.status_code != 200:
            CommonUtil.ExecLog(sModuleInfo, f"read failed: {res.text}", 3)
            return "zeuz_failed"

        rows = _rows_from_sql_result(json.loads(res.text))
        return sr.Set_Shared_Variables(var_name, rows, pretty=True)
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_v2_get_data(data_set):
    """
    table name                 | input parameter    | users
    columns                    | optional parameter | name, email
    data store v2: get data    | common action      | result_var
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        table_name = columns = variable_name = None
        for left, mid, right in data_set:
            key = left.lower().strip()
            if key == "table name":
                table_name = right.strip()
            elif key == "columns":
                columns = right.strip()
            elif "get data" in key:
                variable_name = right.strip()

        if table_name is None or variable_name is None:
            CommonUtil.ExecLog(sModuleInfo, "Table name and Variable Name both need to be provided", 3)
            return "zeuz_failed"

        res = _get_table(table_name)
        if res.status_code != 200:
            CommonUtil.ExecLog(sModuleInfo, "Unable to get datastore v2 data", 3)
            return "zeuz_failed"

        payload = json.loads(res.text)
        rows = payload.get("rows") or []
        if columns:
            wanted = [c.strip() for c in columns.split(",") if c.strip()]
            rows = [{k: r.get(k) for k in wanted} for r in rows]

        sr.Set_Shared_Variables(variable_name, rows, pretty=True)
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_v2_get_stats(data_set):
    """
    table name              | input parameter | users
    data store v2: stats    | common action   | stats_var
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        table_name = variable_name = None
        for left, mid, right in data_set:
            key = left.lower().strip()
            if key == "table name":
                table_name = right.strip()
            elif "stats" in key:
                variable_name = right.strip()

        if table_name is None or variable_name is None:
            CommonUtil.ExecLog(sModuleInfo, "Table name and Variable Name both need to be provided", 3)
            return "zeuz_failed"

        res = _get_table(table_name)
        if res.status_code != 200:
            CommonUtil.ExecLog(sModuleInfo, "Unable to get datastore v2 stats", 3)
            return "zeuz_failed"

        import pandas as pd

        rows = json.loads(res.text).get("rows") or []
        if not rows:
            sr.Set_Shared_Variables(variable_name, {}, pretty=True)
            return "passed"

        df = pd.DataFrame(rows)
        if "_id" in df.columns:
            df = df.drop(columns=["_id"])
        sr.Set_Shared_Variables(variable_name, df.describe(include="all").to_dict(), pretty=True)
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_v2_write(data_set):
    """
    table name              | input parameter    | users
    where                   | input parameter    | status = 'draft'
    data                    | element parameter  | city=Dhaka
    data store v2: write    | common action      | result_var
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        table_name = var_name = where = ""
        data = {}
        for left, mid, right in data_set:
            key = left.strip().lower()
            if key == "table name":
                table_name = right.strip()
            elif key == "where":
                where = right.strip()
            elif key == "data":
                col, _, val = right.strip().partition("=")
                data[col.strip()] = val.strip()
            elif mid.strip().lower() == "action" or key == "data store v2: write":
                var_name = right.strip()

        if not table_name or not data:
            CommonUtil.ExecLog(sModuleInfo, "table name and at least one data row are required", 3)
            return "zeuz_failed"

        set_clause = ", ".join(f"{_quote_ident(k)} = {_sql_str(v)}" for k, v in data.items())
        sql = f"UPDATE {_quote_ident(table_name)} SET {set_clause}"
        if where:
            sql += f" WHERE {_where_to_sql(where)}"

        res = _run_sql(sql, write=True)
        if res.status_code != 200:
            CommonUtil.ExecLog(sModuleInfo, f"write failed: {res.text}", 3)
            return "zeuz_failed"

        body = json.loads(res.text)
        if var_name:
            return sr.Set_Shared_Variables(var_name, body, pretty=True)
        return "passed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_v2_overwrite(data_set):
    """
    table name                 | input parameter      | users
    data                       | input parameter      | [["Alice","a@x.com"],["Bob","b@x.com"]]
    columns                    | optional parameter   | name, email
    data store v2: overwrite   | common action        | response_var
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        table_name = var_name = columns_csv = None
        data = None
        for left, mid, right in data_set:
            key = left.strip().lower()
            if key in ("table name", "table id"):
                table_name = right.strip()
            elif key == "data":
                data = CommonUtil.parse_value_into_object(right.strip())
            elif key == "columns":
                columns_csv = right.strip()
            elif "overwrite" in key:
                var_name = right.strip()

        if None in (table_name, data, var_name):
            CommonUtil.ExecLog(sModuleInfo, "table name, data and var_name are required", 3)
            return "zeuz_failed"

        if not isinstance(data, list):
            CommonUtil.ExecLog(sModuleInfo, "data must be a list of rows", 3)
            return "zeuz_failed"

        meta = _get_table(table_name)
        if meta.status_code != 200:
            CommonUtil.ExecLog(sModuleInfo, f"table not found: {table_name}", 3)
            return "zeuz_failed"

        payload = json.loads(meta.text)
        if columns_csv:
            col_names = [c.strip() for c in columns_csv.split(",") if c.strip()]
        else:
            col_names = [c for c in (payload.get("col_order") or []) if c != "_id"]
            if not col_names:
                col_names = [c["name"] for c in payload.get("schema", []) if c["name"] != "_id"]

        statements = [f"DELETE FROM {_quote_ident(table_name)}"]
        for row in data:
            if isinstance(row, dict):
                cols = list(row.keys())
                vals = [_sql_str(row[c]) for c in cols]
            else:
                cols = col_names
                vals = [_sql_str(cell) for cell in row]
                if len(vals) != len(cols):
                    CommonUtil.ExecLog(sModuleInfo, f"row length {len(vals)} != columns {len(cols)}", 3)
                    return "zeuz_failed"
            col_sql = ", ".join(_quote_ident(c) for c in cols)
            statements.append(
                f"INSERT INTO {_quote_ident(table_name)} ({col_sql}) VALUES ({', '.join(vals)})"
            )

        res = RequestFormatter.request(
            "post",
            _ds2_url(table_name, "write"),
            data=json.dumps({"sql": statements}),
            verify=False,
            **_ds2_headers(),
        )
        if res.status_code != 200:
            CommonUtil.ExecLog(sModuleInfo, f"overwrite failed: {res.text}", 3)
            return "zeuz_failed"
        return sr.Set_Shared_Variables(var_name, json.loads(res.text), pretty=True)
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_v2_insert(data_set):
    """
    table name               | input parameter    | users
    data                     | element parameter  | [{"name":"Alice","email":"a@x.com"}]
    data store v2: insert    | common action      | response_var
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        table_name = var_name = None
        rows = None
        for left, mid, right in data_set:
            key = left.strip().lower()
            if key == "table name":
                table_name = right.strip()
            elif key == "data":
                rows = CommonUtil.parse_value_into_object(right.strip())
            elif mid.strip().lower() == "action" or "insert" in key:
                var_name = right.strip()

        if not table_name or rows is None:
            CommonUtil.ExecLog(sModuleInfo, "table name and data are required", 3)
            return "zeuz_failed"

        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list) or not rows:
            CommonUtil.ExecLog(sModuleInfo, "data must be a non-empty list/dict", 3)
            return "zeuz_failed"

        statements = []
        for row in rows:
            if not isinstance(row, dict):
                CommonUtil.ExecLog(sModuleInfo, "each inserted row must be a dict of column→value", 3)
                return "zeuz_failed"
            cols = list(row.keys())
            col_sql = ", ".join(_quote_ident(c) for c in cols)
            val_sql = ", ".join(_sql_str(row[c]) for c in cols)
            statements.append(
                f"INSERT INTO {_quote_ident(table_name)} ({col_sql}) VALUES ({val_sql})"
            )

        res = RequestFormatter.request(
            "post",
            _ds2_url(table_name, "write"),
            data=json.dumps({"sql": statements}),
            verify=False,
            **_ds2_headers(),
        )
        if res.status_code == 200:
            CommonUtil.ExecLog(sModuleInfo, "data inserted successfully", 1)
            if var_name:
                return sr.Set_Shared_Variables(var_name, json.loads(res.text), pretty=True)
            return "passed"
        CommonUtil.ExecLog(sModuleInfo, f"Can't insert: {res.text}", 3)
        return "zeuz_failed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def data_store_v2_insert_column(data_set):
    """
    table name                      | input parameter     | users
    data                            | element parameter   | email
    type                            | optional parameter  | TEXT
    data store v2: insert column    | common action       | response_var
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        table_name = col_name = var_name = ""
        col_type = "TEXT"
        for left, mid, right in data_set:
            key = left.strip().lower()
            if key == "table name":
                table_name = right.strip()
            elif key == "data":
                col_name = right.strip()
            elif key == "type":
                col_type = right.strip() or "TEXT"
            elif mid.strip().lower() == "action" or "insert column" in key:
                var_name = right.strip()

        if not table_name or not col_name:
            CommonUtil.ExecLog(sModuleInfo, "table name and column name (data) are required", 3)
            return "zeuz_failed"

        res = RequestFormatter.request(
            "post",
            _ds2_url(table_name, "column"),
            data=json.dumps({"name": col_name, "type": col_type}),
            verify=False,
            **_ds2_headers(),
        )
        if res.status_code in (200, 201):
            CommonUtil.ExecLog(sModuleInfo, "column inserted successfully", 1)
            if var_name:
                return sr.Set_Shared_Variables(var_name, json.loads(res.text), pretty=True)
            return "passed"
        CommonUtil.ExecLog(sModuleInfo, f"Can't insert column: {res.text}", 3)
        return "zeuz_failed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def xml_to_dict(data_set):
    """
    """
    import xmltodict

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        filepath = None
        var_name = None
        xml_data = None

        for left, mid, right in data_set:
            left = left.lower()
            if "file path" in left:
                filepath = right.strip()
                filepath = Path(CommonUtil.path_parser(filepath))
            if "xml to dict" in left:
                var_name = right.strip()
            if "xml data" in left:
                xml_data = right

        if filepath is not None:
            if filepath.is_file():
                try:
                    with open(filepath) as xml_file:
                        data_dict = xmltodict.parse(xml_file.read())
                    result = sr.Set_Shared_Variables(var_name, data_dict)
                    return result
                except:
                    CommonUtil.ExecLog(sModuleInfo, "Couldn't read and convert the xml file", 3)
                    return "zeuz_failed"
            else:
                CommonUtil.ExecLog(sModuleInfo, "Invalid file path - the given path does not represent a readable file", 3)
                return "zeuz_failed"
        elif xml_data is not None:
            data_dict = xmltodict.parse(xml_data)
            result = sr.Set_Shared_Variables(var_name, data_dict)
            return result
        else:
            CommonUtil.ExecLog(sModuleInfo, "Please specify either the 'xml data' or 'file path' parameters", 3)
            return "zeuz_failed"

    except:
        CommonUtil.ExecLog(sModuleInfo, "Failed to parse XML into dictionary.", 3)
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def classifier_AI(data_set):
    """Classifier AI. Current model: Facebook-Bart. Tells us what percentage a test falls into a certain category
    Args:
        data_set:
          category      | input parameter   | success/failure
          text          | input parameter   | Username and password matched
          classifier ai | common action     | variable_name

    Returns:
        variable_name = {
            "confidence": 0.9794
        }
    """
    from Framework.module_installer import install_missing_modules
    install_missing_modules(['torch', 'torchvision', 'transformers'])
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    from Framework.AI.NLP import category_score

    try:
        message = ""
        category = ""
        variable_name = ""

        try:
            for left, mid, right in data_set:
                left = left.strip().lower()
                if "category" in left:
                    category = right.strip().lower()
                elif "message" in left:
                    message = right.strip().lower()
                elif "action" in mid:
                    variable_name = right.strip()
        except:
            CommonUtil.ExecLog(sModuleInfo, "Failed to parse data.", 3)
            return "zeuz_failed"

        if not (category and message and variable_name):
            CommonUtil.ExecLog(sModuleInfo, "Category, text and variable name should be provided", 3)
            return "zeuz_failed"

        model_output = category_score(message, category)
        variable_value = {"confidence": model_output["score"]}
        return sr.Set_Shared_Variables(variable_name, variable_value)
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def connect_to_S3(data_set):
    """
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    import boto3

    s3_client_var = None
    credentials_source = "default"
    cred_file_path = None
    s3_client = None
    try:
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "connect to s3" in left:
                s3_client_var = right.strip()
            if "credentials source" in left:
                credentials_source = right.strip()
            if "file path" in left:
                cred_file_path = right.strip()

        if credentials_source == "default":
            try:
                s3_client = boto3.client('s3')
            except:
                return CommonUtil.Exception_Handler(sys.exc_info())

        if credentials_source == "environmental variable":
            import os
            from dotenv import load_dotenv

            load_dotenv()

            try:
                s3_client = boto3.client('s3',aws_access_key_id=os.environ.get('aws_access_key_id'),aws_secret_access_key=os.environ.get('aws_secret_access_key'),region_name=os.environ.get('aws_region_name'))
            except:
                return CommonUtil.Exception_Handler(sys.exc_info())

        if credentials_source == "json file":
            cred_json_obj = json.load(open(cred_file_path))
            try:
                s3_client = boto3.client('s3',aws_access_key_id=cred_json_obj.get('aws_access_key_id'),aws_secret_access_key=cred_json_obj.get('aws_secret_access_key'),region_name=cred_json_obj.get('aws_region_name'))
            except:
                return CommonUtil.Exception_Handler(sys.exc_info())

        if s3_client:
            response = s3_client.list_buckets()
            s3_resource = boto3.resource('s3')
            CommonUtil.ExecLog(sModuleInfo, "Successfully connected to S3 client", 1)
            return sr.Set_Shared_Variables(s3_client_var, s3_resource)

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def upload_to_S3(data_set):
    """
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    import boto3

    try:
        bucket_name = file_name = key_name = s3_resource_var = None
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "file to upload" in left:
                file_name = right.strip()
            if "upload to s3" in left.lower():
                key_name = right.strip()
            if "s3 bucket name" in left.lower():
                bucket_name = right.strip()
            if "s3 resource variable":
                s3_resource_var = right.strip()


        if None in (bucket_name, file_name):
            CommonUtil.ExecLog(sModuleInfo, "Bucket, file and key names should be provided", 3)

        s3_resource = sr.Get_Shared_Variables(s3_resource_var)
        s3_bucket = s3_resource.Bucket(name=bucket_name)
        s3_object = s3_resource.Object(bucket_name=bucket_name, key=key_name)
        s3_object.upload_file(file_name)
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def connect_to_bigquery_client(data_set):
    """
    data_set:
          credentials path           | input parameter   | path to credentails json file
          connect to bigquery client | common action     | client variable name
    """
    from google.cloud import bigquery
    import os

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    cred_path = None
    client_var_name = None
    for left, mid, right in data_set:
        if left.strip().lower() == 'credentials path':
            cred_path = right.strip()
        if left.strip().lower() == 'connect to bigquery client':
            client_var_name = right.strip()


    os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = cred_path

    try:
        client = bigquery.Client()
        sr.Set_Shared_Variables(client_var_name, client)
        return "passed"
    except:
        CommonUtil.ExecLog(sModuleInfo, "Incorrect Credentails", 3)
        return "zeuz_failed"

@logger
def execute_bigquery_query(data_set):
    """
    data_set:
        query                   | input parameter   | query to run
        output variable         | input parameter   | output variable name
        execute bigquery query  | common action     | client variable name
    """

    from google.cloud import bigquery

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    query = None
    client_var_name = None
    output_var_name = None

    for left, mid, right in data_set:
        if left.strip().lower() == 'query':
            query = right.strip()
        if left.strip().lower() == 'execute bigquery query':
            client_var_name = right.strip()
        if left.strip().lower() == 'output variable':
            output_var_name = right.strip()

    if None in (query,client_var_name,output_var_name):
        CommonUtil.ExecLog(sModuleInfo, "Incorrect Dataset", 3)
        return "zeuz_failed"

    try:
        client = sr.Get_Shared_Variables(client_var_name)
        query_job = client.query(query)
        result = query_job.result()
        data = [dict(d.items()) for d in result]
        sr.Set_Shared_Variables(output_var_name, data)
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def connect_to_google_service_account(data_set):
    """
    data_set:
          credentials path                      | input parameter   | path to credentails json file
          connect to google service client      | common action     | client variable name
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Actions involving the Google service account may not function correctly without a virtual environment.", 2)
    cred_path = None
    client_var_name = None
    for left, _, right in data_set:
        if left.strip().lower() == 'credentials path':
            cred_path = right.strip()
        if left.strip().lower() == 'connect to google service client':
            client_var_name = right.strip()

    try:
        from google.cloud import storage
        client = storage.Client.from_service_account_json(json_credentials_path=cred_path)
        sr.Set_Shared_Variables(client_var_name, client)
        return "passed"
    except:
        CommonUtil.ExecLog(sModuleInfo, "Incorrect Credentails", 3)
        return "zeuz_failed"

@logger
def upload_to_google_storage_bucket(data_set):
    """
    data_set:
        filepath                            | input parameter   | filepath
        bucket                              | input parameter   | bucket name
        upload to google storage bucket     | common action     | client variable name
    """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    CommonUtil.ExecLog(sModuleInfo, "Actions involving the Google service account may not function correctly without a virtual environment.", 2)
    filepath = None
    client_var_name = None
    bucket = None

    for left, _, right in data_set:
        if left.strip().lower() == 'filepath':
            filepath = right.strip()
        if left.strip().lower() == 'upload to google storage bucket':
            client_var_name = right.strip()
        if left.strip().lower() == 'bucket':
            bucket = right.strip()

    if None in (filepath,client_var_name,bucket):
        CommonUtil.ExecLog(sModuleInfo, "Incorrect Dataset", 3)
        return "zeuz_failed"

    try:
        client = sr.Get_Shared_Variables(client_var_name)
        bucket = client.get_bucket(bucket)
        blob = bucket.blob(os.path.basename(filepath))
        blob.upload_from_filename(filepath)
        CommonUtil.ExecLog(sModuleInfo, f'File {filepath} uploaded to {bucket}.')
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def text_to_speech(data_set):
    """
        Convert text to speech using google gTTS library
    """
    from gtts import gTTS
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    try:
        dialogue_data = speaker = output_filename = None
        language = 'en'
        top_level_domain = 'us'

        for left, mid, right in data_set:
            if "dialogue" in left:
                dialogue_data = eval(right.strip())
            if "speaker" in left:
                try:
                    speaker = right.strip()
                except:
                    CommonUtil.ExecLog(sModuleInfo, "Unable to parse dialogue json", 3)
                    return "zeuz_failed"
            if "text to speech" in left:
                output_filename = right.strip()
            if "language" in left:
                language = right.strip()
            if "accent" in left:
                top_level_domain = right.strip()

        if None in (dialogue_data, speaker, output_filename):
            CommonUtil.ExecLog(sModuleInfo, "Incorrect dataset", 3)
            return "zeuz_failed"

        full_speech = ".".join([s['speech'] for s in dialogue_data if s['speaker'] == speaker ])
        tts = gTTS(text=full_speech, lang=language, tld=top_level_domain)
        full_filepath = Path(sr.Get_Shared_Variables("zeuz_download_folder"),output_filename)
        CommonUtil.ExecLog(sModuleInfo, f"Speech file saved to - {full_filepath}", 1)
        tts.save(full_filepath)
        return "passed"
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def start_ssh_tunnel(data_set):

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    host_ip = None
    ssh_user = None
    private_key_path = None
    remote_bind_host = "127.0.0.1"
    local_bind_host = "127.0.0.1"
    local_port = None
    remote_port = None
    tunnel_var = None

    for left, mid, right in data_set:
        if left == 'host ip':
            host_ip = right.strip()
        elif left == 'ssh user':
            ssh_user = right.strip()
        elif left == 'private key path':
            private_key_path = right.strip()
        elif left == 'remote_bind_host':
            remote_bind_host = right.strip()
        elif left == 'local_bind_host':
            local_bind_host = right.strip()
        elif left == 'local port':
            local_port = int(right.strip())
        elif left == 'remote port':
            remote_port = int(right.strip())
        elif left == 'start ssh tunnel':
            tunnel_var = right.strip()

    missing = [x for x in [host_ip,ssh_user,private_key_path,local_port, remote_port, tunnel_var] if x == None]
    if missing:
        CommonUtil.ExecLog(sModuleInfo, f"{', '.join(missing)} needs to be provided", 3)
        return "zeuz_failed"

    tunneling_script_path = Path(os.getcwd()) / 'Utilities' / 'ssh_tunnel.py'

    command = [
        "python",
        str(tunneling_script_path),
        "--host_ip", host_ip,
        "--ssh_user", ssh_user,
        "--private_key_path", private_key_path,
        "--remote_bind_host", "127.0.0.1",
        "--local_bind_host", "127.0.0.1",
        "--local_port", str(local_port),
        "--remote_port", str(remote_port)
    ]

    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    from time import sleep
    import socket
    sleep(5)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(5)
        try:
            s.connect((local_bind_host, local_port))
        except (socket.timeout, socket.error):
            CommonUtil.ExecLog(sModuleInfo, f"SSH Tunnel can not be established", 3)
            return "zeuz_failed"

        sr.Set_Shared_Variables(tunnel_var, process.pid)
        CommonUtil.ExecLog(sModuleInfo, f"SSH Tunnel is established", 1)
        return "passed"



@logger
def stop_ssh_tunnel(data_set):

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    tunnel_pid = None
    for left, mid, right in data_set:
        if left == 'stop ssh tunnel':
            tunnel_pid = int(right.strip())

    subprocess.run(['kill', str(tunnel_pid)], check=True)
    CommonUtil.ExecLog(sModuleInfo, f"SSH Tunnel is closed", 1)

    return "passed"

@logger
def proxy_server(data_set):
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    proxy_var = None
    action = None
    port = 8080
    for left, mid, right in data_set:
        if left.lower().strip() == 'action':
            action = 'start' if right.lower().strip() == 'start' else 'stop'
        if left.lower().strip() == 'port':
            port = int(right.strip())
        if left.lower().strip() == 'proxy server':
            proxy_var = right.strip()

    if action is None:
        CommonUtil.ExecLog(sModuleInfo, "Incorrect dataset", 3)
        return "zeuz_failed"

    def is_port_in_use(port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            return sock.connect_ex(('localhost', port)) == 0

    if action == 'start':
        # Check if the port is already in use
        if is_port_in_use(port):
            CommonUtil.ExecLog(sModuleInfo, f"Port {port} is already in use.", 3)
            return "zeuz_failed"

        CommonUtil.ExecLog(sModuleInfo, f"{action.capitalize()}ing proxy server on port {port}", 1)

        proxy_log_dir = Path(sr.Get_Shared_Variables("zeuz_download_folder")).parent / 'proxy_log'
        os.makedirs(proxy_log_dir, exist_ok=True)
        mitm_proxy_path = Path(__file__).parent / "mitm_proxy.py"
        output_file_path = proxy_log_dir / 'mitm.log'  # Output file to save the logs
        CommonUtil.ExecLog(sModuleInfo, f"Proxy Log file: {output_file_path}", 1)

        captured_network_file_path = proxy_log_dir / 'captured_network_data.csv'
        CommonUtil.ExecLog(sModuleInfo, f"Captured Network file: {captured_network_file_path}", 1)

        # Open the output file in append mode
        with open(r'{}'.format(output_file_path), 'a') as output_file:
            # Start the subprocess
            process = subprocess.Popen(
                [
                    "mitmdump",
                    "-s",
                    f"{mitm_proxy_path}",
                    "-p",
                    str(port),
                    "--set",
                    f"output_file_path={captured_network_file_path}",
                ],
                stdout=output_file,  # Redirect stdout to the file
                stderr=output_file,  # Redirect stderr to the file
            )

        pid = process.pid
        CommonUtil.mitm_proxy_pids.append(pid)
        CommonUtil.ExecLog(sModuleInfo, f"Started process with PID: {pid}", 1)

        sr.Set_Shared_Variables(proxy_var, {"pid": pid, "captured_network_file_path": captured_network_file_path, "log_file": output_file_path})
        return "passed"
    else:
        # Action is stop
        if CommonUtil.mitm_proxy_pids:
            try:
                pid = CommonUtil.mitm_proxy_pids[0]
                os.kill(pid, signal.SIGTERM)
                CommonUtil.ExecLog(sModuleInfo, f"Process with PID {pid} has been terminated.", 1)
                CommonUtil.mitm_proxy_pids.pop()
            except OSError as e:
                CommonUtil.ExecLog(sModuleInfo, f"Error: {e}", 3)

        CommonUtil.ExecLog(sModuleInfo, f"{action.capitalize()}ing proxy server on port {port}", 1)
        return "passed"


@logger
def is_valid_path(path):
    """
    Check if a given string is a valid path.
    
    :param path: The string to check.
    :return: True if the string is a valid path, False otherwise.
    """
    try:
        # Attempt to normalize the path
        normalized_path = os.path.normpath(path)
        # Check if the directory part of the path can be resolved
        directory = os.path.dirname(normalized_path)
        if directory:
            return True
    except Exception as e:
        return False
    return False

@logger
def json_detect_from_file_and_Data(data):
    """
    Detect if the input is a file path or JSON data.
    
    :param data: The input data (file path or JSON string).
    :return: A dictionary containing flags, the error message (if any), and parsed data.
    """
    result = {
        "Convert_file_to_file": False,  # True if file path, False if JSON string
        "error": "",  # Error message if detection fails
        "parsed_data": ""  # Parsed JSON data or Empty if input is invalid
    }
    
    try:
        # Check if the input is a valid file path
        if os.path.isfile(data):
            result["Convert_file_to_file"] = True
            with open(data, 'r') as file:
                result["parsed_data"] = json.load(file)  # Load JSON data from the file
        else:
            # Try to parse the input as JSON data
            result["parsed_data"] = json.loads(data)
            result["Convert_file_to_file"] = False
    except Exception as e:
        # Handle exceptions and set the error message
        result["error"] = str(e)
    
    return result

@logger
def json_to_csv(data_set):
    """Save JSON Data into CSV file or Variable.

    Accepts any valid JSON data in file.

    Args:
        data_set:
          input json file or Data    | element parameter  | Path to the input JSON file or Direct JSON data.
          json to csv        | common action      | Path to the output CSV file or Output Variable Name.

    Returns:
        "passed" if success.
        "zeuz_failed" otherwise.
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:
        json_file = None
        variable_name = None
        csv_file_or_variable = ""
        success = None
        output = {}
        try:
            for left, mid, right in data_set:
                left = left.strip().lower()
                if "input json" in left:
                    json_file = right.strip().lower()
                elif "action" in mid:
                    csv_file_or_variable = right.strip()

            output = json_detect_from_file_and_Data(json_file)
            #print(output['parsed_data']);
            #print(output['Convert_file_to_file']);            
            if  output["error"] != "":
                CommonUtil.ExecLog(sModuleInfo,  output['error'], 3)
                return "zeuz_failed"
        except:
            CommonUtil.ExecLog(sModuleInfo, "Failed to parse data.", 3)
            traceback.print_exc()
            return "zeuz_failed"
        
        try:
            # TRY CONVERT FROM FILE TO FILE            
            if is_valid_path(csv_file_or_variable):
                success = do_json_to_csv(output["parsed_data"], csv_file_or_variable)
                if(success):
                    CommonUtil.ExecLog(sModuleInfo, "Successfully Saved JSON file into CSV file", 1)
                    return "passed"
                return "zeuz_failed" 
            # TRY TO SAVE INTO VARIABLE
            sr.Set_Shared_Variables(csv_file_or_variable, output["parsed_data"])
            return "passed"
        except Exception as e:
            return CommonUtil.Exception_Handler(sys.exc_info())
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())

@logger
def do_json_to_csv(data, csv_file):
    """
    Convert a JSON data to a CSV file.
    
    :param data: Input JSON data.
    :param csv_file: Path to the output CSV file.
    """
    try:
        # Check if JSON data is a list of dictionaries
        if isinstance(data, list) and all(isinstance(item, dict) for item in data):
            # Open the CSV file for writing
            with open(csv_file, 'w', newline='', encoding='utf-8') as cf:
                writer = csv.DictWriter(cf, fieldnames=data[0].keys())
                writer.writeheader()
                writer.writerows(data)
            print(f"Successfully converted JSON to CSV at {csv_file}")
            return True
        else:
            print("JSON file does not contain a list of dictionaries.")
        return False
    except Exception as e:
        print(f"An error occurred: {e}")
        return False


@logger
def render_jinja_template(data_set):
    """
    Renders a Jinja template using user-provided data.
    data_set:
          template text         | input parameter    | Hello, {{ name }}!
          data input            | input parameter    | {"name": "Mini"}
          settings              | optional parameter | {"undefined": "lenient"} <-- what to do with undefined values in the template
          render jinja template | common action      | output_variable_name
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME  # type: ignore

    try:
        # Initialize variables
        template_text: str | None = None
        data_input: dict[str, Any] = {}
        settings: dict[str, Any] = {}
        variable_name: str | None = None
        print_output: bool = True

        # Parse inputs from data_set
        for left, mid, right in data_set:
            left = left.lower().strip()

            if "action" in mid:
                variable_name = right.strip()
            elif "template text" in left:
                template_text = right
            elif "data input" in left:
                try:
                    data_input = CommonUtil.parse_value_into_object(right.strip())
                except:  # noqa: E722
                    data_input = {}
            elif "settings" in left:
                try:
                    settings = CommonUtil.parse_value_into_object(right.strip())
                except:  # noqa: E722
                    settings = {}
            elif "print output" in left:
                print_output = CommonUtil.parse_value_into_object(right.strip()) is True

        # Validate required inputs
        if not template_text:
            CommonUtil.ExecLog(
                sModuleInfo, "Template text is missing", 3
            )
            return "zeuz_failed"
        if variable_name is None or len(variable_name) == 0:
            CommonUtil.ExecLog(
                sModuleInfo, "Output variable name is missing", 3
            )
            return "zeuz_failed"

        # Import Jinja2 and set up environment
        from jinja2 import Environment
        env = Environment(**settings)

        # Render the template
        template = env.from_string(template_text)
        rendered_output: str = template.render(data_input)

        sr.Set_Shared_Variables(variable_name, rendered_output)

        # Log the rendered template
        if print_output:
            CommonUtil.ExecLog(
                sModuleInfo, f"Rendered Output:\n{rendered_output}", 5
            )
        return "passed"

    except Exception:
        # Handle exceptions
        return CommonUtil.Exception_Handler(sys.exc_info())


@logger
def download_chrome_extension(data_set):
    """
    This function downloads a Chrome extension CRX file using the extension ID
    
    Args:
        data_set:
            ------------------------------------------------------------------------------
            extension id                  | input parameter | jhbgaabkbcfjgjldjeddmofchgpjlhnj
            download directory            | input parameter | C:/Downloads
            download chrome extension     | common action   | result
            ------------------------------------------------------------------------------
    
    Return:
        `passed` if success
        `zeuz_failed` if fails
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
    
    try:
        extension_id = None
        download_dir = None
        
        for left, mid, right in data_set:
            left = left.strip().lower()
            if "extension id" == left:
                extension_id = right.strip()
            if "download directory" == left:
                download_dir = CommonUtil.path_parser(right.strip())
        
        if extension_id is None:
            CommonUtil.ExecLog(sModuleInfo, "Please provide the extension ID", 3)
            return "zeuz_failed"
        
        if download_dir is None:
            download_dir = sr.Get_Shared_Variables("zeuz_download_folder")
            CommonUtil.ExecLog(sModuleInfo, f"Using default download directory: {download_dir}", 1)
        
        # Make sure the download directory exists
        os.makedirs(download_dir, exist_ok=True)
        
        # Get the CRX download link
        url = "https://www.crx4chrome.com/crx-url.php"
        headers = {
            "Referer": f"https://www.crx4chrome.com/crx-downloader/{extension_id}",
        }
        data = {"id": extension_id}
        
        CommonUtil.ExecLog(sModuleInfo, f"Requesting download link for extension ID: {extension_id}", 1)
        response = requests.post(url, headers=headers, data=data, verify=False)
        
        if response.status_code != 200:
            CommonUtil.ExecLog(sModuleInfo, f"Failed to get download link. Status code: {response.status_code}", 3)
            return "zeuz_failed"

        match = re.search(r'href="(https://clients2\.googleusercontent\.com/crx/blobs/[^\"]+\.crx)"', response.text)
        if not match or not match.group(1).startswith("http"):
            CommonUtil.ExecLog(sModuleInfo, f"Invalid download link received: {match.group(1)}", 3)
            return "zeuz_failed"
        
        download_link = match.group(1)
        
        # Download the CRX file
        CommonUtil.ExecLog(sModuleInfo, f"Downloading extension from: {download_link}", 1)
        crx_filename = f"{extension_id}.crx"
        crx_path = os.path.join(download_dir, crx_filename)
        
        with requests.get(download_link, stream=True, verify=False) as r:
            r.raise_for_status()
            with open(crx_path, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)
        
        CommonUtil.ExecLog(sModuleInfo, f"Extension downloaded successfully to: {crx_path}", 1)
        return "passed"
    
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())

#this function is used in the accessibilit_test action

def create_summary_report(result):

    """Create a summary report from the raw axe results."""
    summary = {
        "test_info": {
            "url": result.get("url", "Unknown"),
            "timestamp": result.get("timestamp", "Unknown"),
            "test_date": datetime.now().isoformat()
        },
        "summary": {
            "violations_count": len(result.get("violations", [])),
            "passes_count": len(result.get("passes", [])),
            "inapplicable_count": len(result.get("inapplicable", [])),
            "incomplete_count": len(result.get("incomplete", []))
        },
        "violations_summary": [],
        "passes_summary": []
    }

    # Process violations
    for violation in result.get("violations", []):
        violation_summary = {
            "id": violation.get("id", "Unknown"),
            "description": violation.get("description", "No description"),
            "impact": violation.get("impact", "Unknown"),
            "help": violation.get("help", "No help available"),
            "helpUrl": violation.get("helpUrl", ""),
            "tags": violation.get("tags", []),
            "nodes_count": len(violation.get("nodes", [])),
            "nodes": []
        }

        # Add first few affected elements
        for node in violation.get("nodes", [])[:3]:
            node_info = {
                "html": node.get("html", ""),
                "target": node.get("target", []),
                "failureSummary": node.get("failureSummary", "")
            }
            violation_summary["nodes"].append(node_info)

        summary["violations_summary"].append(violation_summary)

    # Process passes
    for passed in result.get("passes", []):
        pass_summary = {
            "id": passed.get("id", "Unknown"),
            "description": passed.get("description", "No description"),
            "impact": passed.get("impact", "Unknown"),
            "tags": passed.get("tags", []),
            "nodes_count": len(passed.get("nodes", []))
        }
        summary["passes_summary"].append(pass_summary)

    return summary

#this function is used in the accessibilit_test action

def safe_join_target(target):
    """Safely join target field which can be a list or other types."""
    try:
        if not target:
            return "No target"
        if isinstance(target, list):
            # Handle nested lists and complex structures
            result = []
            for item in target:
                if isinstance(item, list):
                    result.append(', '.join(str(x) for x in item))
                else:
                    result.append(str(item))
            return ', '.join(result)
        return str(target)
    except Exception as e:
        return f"Target error: {str(e)}"

#this function is used in the accessibilit_test action

def create_html_report(result, summary):
    """Create a detailed HTML report from the raw axe results using Jinja2 templates."""
    
    from jinja2 import Environment, select_autoescape
    import html
    
    # Format the test date for display
    if 'test_date' in summary['test_info']:
        try:
            from datetime import datetime
            test_date = datetime.fromisoformat(summary['test_info']['test_date'])
            summary['test_info']['test_date_formatted'] = test_date.strftime('%Y-%m-%d %H:%M:%S')
        except:
            summary['test_info']['test_date_formatted'] = summary['test_info']['test_date']
    else:
        summary['test_info']['test_date_formatted'] = 'Unknown'
    
    # Jinja2 template with autoescaping
    env = Environment(autoescape=select_autoescape(['html', 'xml']))
    env.globals['safe_join_target'] = safe_join_target
    
    # Read template from external file in the Html_templates directory
    import os
    template_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'Html_templates', 'accessibility_html_template.html')
    
    with open(template_path, 'r', encoding='utf-8') as f:
        template_content = f.read()
    template = env.from_string(template_content)
    
    return template.render(result=result, summary=summary)




@logger
def accessibility_test(data_set):
    """
    This function test the accessibility of a web page . First navigate to the website and then test the accessibility.
    
    Args:
        data_set:
            ------------------------------------------------------------------------------
            accessibilty test     | common action   | accessibility test
            ------------------------------------------------------------------------------
    
    Return:
        `passed` and generate 3 reports (raw json resutl, html report, summary report) if success
        `zeuz_failed` if fails
    """
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    try:

        from axe_selenium_python import Axe

        if sr.Test_Shared_Variables("selenium_driver"):
            common_driver = sr.Get_Shared_Variables("selenium_driver")
        else:
            CommonUtil.ExecLog(
                sModuleInfo,
                "Could not dynamically locate correct driver. You either did not initiate it with a valid action that populates it, or you called this function with a module name that doesn't support this function",
                3,
            )
            return "zeuz_failed"

    

        time.sleep(5) #to load the images properly

        axe = Axe(common_driver)

        axe.inject()

        result = axe.run()

        # Log results summary
        violations_count = len(result.get('violations', []))
        passes_count = len(result.get('passes', []))

        
    

        # Get zeuz_download_folder for saving reports (will be uploaded to server)
        try:
            if sr.Test_Shared_Variables("zeuz_download_folder"):
                zeuz_download_folder = sr.Get_Shared_Variables("zeuz_download_folder")
                reports_dir = str(Path(zeuz_download_folder))
                CommonUtil.ExecLog(sModuleInfo, f"Saving accessibility reports to zeuz_download_folder: {reports_dir}", 1)
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "zeuz_download_folder not found. Using current directory for reports.",
                    2,
                )
                reports_dir = "Accessibility Test Report"
        except Exception as e:
            CommonUtil.ExecLog(
                sModuleInfo,
                f"Failed to get zeuz_download_folder: {str(e)}. Using current directory.",
                2,
            )
            reports_dir = "Accessibility Test Report"
        
        try:
            os.makedirs(reports_dir, exist_ok=True)
            CommonUtil.ExecLog(sModuleInfo, f"Reports directory created/verified: {reports_dir}", 1)
        except Exception as e:
            CommonUtil.ExecLog(sModuleInfo, f"Failed to create reports directory: {str(e)}", 3)
            return "zeuz_failed"

        # Generate dynamic filename with timestamp and URL
        current_time = datetime.now().strftime("%Y%m%d_%H%M%S")
        url = result.get("url", "unknown_page")
        # Clean URL for filename (remove special characters)
        url_clean = re.sub(r'[^\w\-_.]', '_', url.replace('https://', '').replace('http://', ''))
        if len(url_clean) > 50:  # Limit length
            url_clean = url_clean[:50]
        
        # 1. Raw JSON Report
        try:
            json_filename = f"accessibility_result_{url_clean}_{current_time}.json"
            json_path = os.path.join(reports_dir, json_filename)
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(result, f, indent=2, ensure_ascii=False)
            CommonUtil.ExecLog(sModuleInfo, f"Raw JSON report saved to zeuz_download_folder: {json_path}", 1)
        except Exception as e:
            CommonUtil.ExecLog(sModuleInfo, f"Failed to save raw JSON report: {str(e)}", 3)
            return "zeuz_failed"

        # 2. Summary JSON Report
        try:
            summary = create_summary_report(result)
            summary_filename = f"accessibility_summary_{url_clean}_{current_time}.json"
            summary_path = os.path.join(reports_dir, summary_filename)
            with open(summary_path, 'w', encoding='utf-8') as f:
                json.dump(summary, f, indent=2, ensure_ascii=False)
            CommonUtil.ExecLog(sModuleInfo, f"Summary JSON report saved to zeuz_download_folder: {summary_path}", 1)
        except Exception as e:
            CommonUtil.ExecLog(sModuleInfo, f"Failed to create summary report: {str(e)}", 3)
            return "zeuz_failed"

        # 3. HTML Report
        try:
            html_report = create_html_report(result, summary)
            html_filename = f"accessibility_report_{url_clean}_{current_time}.html"
            html_path = os.path.join(reports_dir, html_filename)
            with open(html_path, 'w', encoding='utf-8') as f:
                f.write(html_report)
            CommonUtil.ExecLog(sModuleInfo, f"HTML report saved to zeuz_download_folder: {html_path}", 1)
        except Exception as e:
            CommonUtil.ExecLog(sModuleInfo, f"Failed to create HTML report: {str(e)}", 3)
            return "zeuz_failed"


        # Display console summary
        summary_message = f"""SUMMARY STATISTICS:
   [X] Violations: {summary['summary']['violations_count']}
   [V] Tests Passed: {summary['summary']['passes_count']}
   [!] Inapplicable: {summary['summary']['inapplicable_count']}
   [~] Incomplete: {summary['summary']['incomplete_count']}
Reports generated and saved to zeuz_download_folder:
  - {json_filename} (raw data)
  - {summary_filename} (summary)
  - {html_filename} (visual report)
Location: {reports_dir}

"""

        CommonUtil.ExecLog(sModuleInfo, summary_message, 5)
        CommonUtil.ExecLog(sModuleInfo, f"Accessibility test completed successfully for webpage: {url}", 1)
        return "passed"

    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())
