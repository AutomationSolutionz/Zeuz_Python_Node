# -*- coding: utf-8 -*-
# -*- coding: cp1252 -*-
"""
Created on Jun 21, 2017
@author: Built_In_Automation Solutionz Inc.
"""
import sys, time, re
import inspect
import traceback
from typing import Literal
from pathlib import Path
from Framework.Utilities import CommonUtil
from Framework.Utilities.CommonUtil import passed_tag_list, failed_tag_list
from Framework.Utilities.verbose_log import vtimed_func, vlog, VERBOSE as _VERBOSE
from Framework.Built_In_Automation.Shared_Resources import (
    BuiltInFunctionSharedResources as sr,
)
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.by import By
from appium.webdriver.common.appiumby import AppiumBy
import selenium
from xml.etree.ElementTree import tostring, fromstring
global WebDriver_Wait
WebDriver_Wait = 2
global generic_driver
generic_driver = None
# driver type will be set globally so we can use it anytime
global driver_type
driver_type = None

MODULE_NAME = inspect.getmodulename(__file__)

def build_css_selector_query(dataset:list[list[str]]) -> str:
    """ Builds css selector query from dataset """
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        query = ""
        element_parameter_list = []
        parent_parameter_list = []
        for left, mid, right in dataset:
            mid_ = mid.replace(" ", "").lower()
            if "elementparameter" == mid_:
                element_parameter_list.append((left, right))
                if left == "css selector":
                    return right
            elif "parent" in mid_ and "parameter" in mid_:
                parent_parameter_list.append([left, right])
            elif "sibling" in mid_ and "parameter" in mid_:
                CommonUtil.ExecLog(sModuleInfo, "Sibling parameter is not supported in css selector", 2)
            elif "child" in mid_ and "parameter" in mid_:
                CommonUtil.ExecLog(sModuleInfo, "Child parameter is not supported in css selector", 2)
            elif "preceding" in mid_ and "parameter" in mid_:
                CommonUtil.ExecLog(sModuleInfo, "Preceding parameter is not supported in css selector", 2)
            elif "following" in mid_ and "parameter" in mid_:
                CommonUtil.ExecLog(sModuleInfo, "Following parameter is not supported in css selector", 2)

        for left, right in parent_parameter_list:
            if left == "tag":
                query = right + query
                break
        else:
            if len(parent_parameter_list) > 0:
                query = "*" + query

        for left, right in parent_parameter_list:
            if left == "tag":
                pass
            elif left == "text":
                CommonUtil.ExecLog(sModuleInfo, "Text parameter is not supported in css selector", 2)
            elif left == "xpath":
                CommonUtil.ExecLog(sModuleInfo, "xpath parameter is not supported in css selector", 2)
            elif left != "index":
                quote = "'" if '"' in right else '"'
                query += f"[{left}={quote}{right}{quote}]"

        if len(parent_parameter_list) > 0:
            query += " "

        for left, right in element_parameter_list:
            if left == "tag":
                query += right
                break
        else:
            query += "*"

        for left, right in element_parameter_list:
            if left == "tag":
                pass
            elif left == "text":
                CommonUtil.ExecLog(sModuleInfo, "Text parameter is not supported in css selector", 2)
            elif left == "xpath":
                CommonUtil.ExecLog(sModuleInfo, "xpath parameter is not supported in css selector", 2)
            elif left != "index":
                quote = "'" if '"' in right else '"'
                query += f"[{left}={quote}{right}{quote}]"

        return query

    except:
        CommonUtil.Exception_Handler(sys.exc_info())
        return ""

get_element_return_type = list[selenium.webdriver.remote.webelement.WebElement] | Literal["zeuz_failed"] | selenium.webdriver.remote.webelement.WebElement
@vtimed_func("LocateElement.shadow_root_elements")
def shadow_root_elements(shadow_root_ds: list[list[str]], element_ds: list[list[str]], Filter: str, element_wait: float, return_all_elements: bool) -> get_element_return_type:
    """Traverses nested shadow roots and returns the target element"""

    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        current_root = generic_driver  # Start with main document

        shadow_root_params = []
        parent_params = []
        for shadow_param in shadow_root_ds:
            left = shadow_param[0].strip().lower()
            mid = shadow_param[1].strip().lower()
            right = shadow_param[2].strip()

            if "text" in left:
                CommonUtil.ExecLog(
                    sModuleInfo, 
                    f"Shadow DOM does not support XPath expressions with 'text()'. Please use an attribute-based or tag-based selector instead to identify the element.", 
                    3
                )
                return "zeuz_failed"
            
            words = mid.strip().split()
            if len(words) < 3 or len(words) > 4:
                CommonUtil.ExecLog(sModuleInfo, f"Invalid shadow root parameter format: {mid}", 3)
                return "zeuz_failed"
            idx = int(words[1]) if len(words) == 4 else 1
            param = ' '.join(words[-2:])

            if "parent" in param:
                parent_params.append((idx, [left, param, right]))
            elif "element" in param:
                shadow_root_params.append((idx, [left, param, right]))
            else:
                CommonUtil.ExecLog(
                    sModuleInfo, 
                    f"Invalid parameter '{param}' encountered for shadow DOM access. Only 'parent parameter' and 'element parameter' are supported.", 
                    3
                )
                return "zeuz_failed"

        # Check for duplicate indices
        indices1 = [idx for idx, _ in parent_params]
        indices2 = [idx for idx, _ in shadow_root_params]
        if (len(indices1) != len(set(indices1))) or (len(indices2) != len(set(indices2))):
            CommonUtil.ExecLog(sModuleInfo, "Duplicate shadow root indices found. Use 'sr 1', 'sr 2', etc.", 3)
            return "zeuz_failed"

        parent_params.sort(key=lambda x: x[0])
        shadow_root_params.sort(key=lambda x: x[0])

        # Traverse each shadow root level
        for idx, shadow_param in shadow_root_params:
            shadow_host_query = None
            locator_type = None
            for idx2, parent_param in parent_params:
                if idx == idx2:
                    if idx == 1:
                        shadow_host_query, query_type = _construct_query([parent_param, shadow_param])
                        locator_type = By.XPATH if query_type == "xpath" else By.CSS_SELECTOR
                    else:
                        shadow_host_query = build_css_selector_query([parent_param, shadow_param])
                    break

            # Build CSS selector for the current shadow host
            if not shadow_host_query:
                if idx == 1:  # First shadow root without parent, use XPath
                    shadow_host_query, query_type = _construct_query([shadow_param])
                    locator_type = By.XPATH if query_type == "xpath" else By.CSS_SELECTOR
                else:
                    shadow_host_query = build_css_selector_query([shadow_param])
                    locator_type = By.CSS_SELECTOR
            shadow_host_index = _locate_index_number([shadow_param]) or 0

            CommonUtil.ExecLog(
                sModuleInfo, 
                f"To locate the Element we used {locator_type}:\n{shadow_host_query}", 
                5
            )

            elements = None
            if locator_type == By.XPATH:
                elements = current_root.find_elements(By.XPATH, shadow_host_query)
            else:
                elements = current_root.find_elements(By.CSS_SELECTOR, shadow_host_query)

            filtered_elements = filter_elements(elements, Filter)
            if not filtered_elements:
                CommonUtil.ExecLog(sModuleInfo, "Shadow host element not found", 3)
                return "zeuz_failed"
            shadow_host = filtered_elements[shadow_host_index]

            # Access the shadow root
            shadow_root = generic_driver.execute_script('return arguments[0].shadowRoot', shadow_host)
            if not shadow_root:
                CommonUtil.ExecLog(sModuleInfo, "No shadow root found for element", 3)
                return "zeuz_failed"
            current_root = shadow_root

        # Locate the target element in the deepest shadow root
        element_query = build_css_selector_query(element_ds)
        index = _locate_index_number(element_ds) or 0
        elements = current_root.find_elements(By.CSS_SELECTOR, element_query)
        filtered_elements = filter_elements(elements, Filter)

        if return_all_elements:
            return filtered_elements
        return filtered_elements[index] if filtered_elements else []
    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


@vtimed_func("LocateElement.Get_Element")
def Get_Element(step_data_set, driver, query_debug=False, return_all_elements=False, element_wait=None, *, single_attempt=False) -> get_element_return_type:
    """
    This function will return "zeuz_failed" if something went wrong, else it will always return a single element
    For Selenium disappearance polls, single_attempt skips the appearance wait and missing-frame diagnostics.
    if you are trying to produce a query from a step dataset, make sure you provide query_debug =True.  This is
    good when you are just trying to see how your step data would be converted to a query for testing local runs
    """
    if _is_playwright_object(driver):
        return _playwright_get_element(
            step_data_set, driver, return_all_elements=return_all_elements, element_wait=element_wait
        )
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        global generic_driver
        generic_driver = driver
        # Check the driver that is given and set the driver type
        global driver_type
        driver_type = _driver_type(query_debug)

        # Checking whether the given element is web element or web driver
        if isinstance(driver, selenium.webdriver.remote.webelement.WebElement):
            web_element_object = True
        else:
            web_element_object = False

        if element_wait is not None:
            element_wait = float(element_wait)

        if driver_type == None:
            CommonUtil.ExecLog(
                sModuleInfo, "Incorrect driver. Please validate driver", 3
            )
            return "zeuz_failed"

        # We need to switch to default content just in case previous action switched to something else
        try:
            if driver_type == "selenium":
                pass
            elif driver_type == "appium":
                # If we find a '|' character in the left column, then try to check the platform
                # and filter the appropriate data for the left column by removing '|'
                device_platform = (
                    generic_driver.capabilities["platformName"].strip().lower()
                )
                cleaned_data_set = []
                str_to_strip = "|*|"
                for left, middle, right in step_data_set:
                    if "element parameter" in middle:
                        # Split the attribute field if str_to_strip is present
                        if left.find(str_to_strip) != -1:
                            if device_platform == "android":
                                left = left.split(str_to_strip)[0].strip()
                            elif device_platform == "ios":
                                left = left.split(str_to_strip)[1].strip()

                        # Split the value field if str_to_strip is present
                        if right.find(str_to_strip) != -1:
                            if device_platform == "android":
                                right = right.split(str_to_strip)[0].strip()
                            elif device_platform == "ios":
                                right = right.split(str_to_strip)[1].strip()

                    new_row = (
                        left,
                        middle,
                        right,
                    )
                    cleaned_data_set.append(new_row)

                step_data_set = cleaned_data_set

                new_step_data = []
                for row in step_data_set:
                    if row[0] == "resource-id" and str(row[2]).startswith("*"):
                        new_value = row[2]
                        new_value = (
                            sr.Get_Shared_Variables("package_name")
                            + ":id/"
                            + new_value[1:]
                        )
                        new_row = [row[0], row[1], new_value]
                        new_step_data.append(new_row)
                    else:
                        new_step_data.append(row)
                step_data_set = new_step_data
        except Exception as e:
            pass  # Exceptions happen when we have an alert, but is not a problem

        save_parameter = ""
        get_parameter = ""
        Filter = ""
        text_filter_cond = False
        shadow_root_ds = []
        element_ds = []
        for row in step_data_set:
            if row[1] == "save parameter":
                if row[2] != "ignore":
                    save_parameter = row[0]
            elif row[1].strip().lower() == "get parameter":
                if row[2].strip().startswith("%|") and row[2].strip().endswith("|%"):
                    get_parameter = row[2].strip().strip("%").strip("|")
                else:
                    CommonUtil.ExecLog(sModuleInfo, "Use '%| |%' sign at right column to get variable value", 3)
                    return "zeuz_failed"
            elif row[1].strip().lower() == "optional parameter":
                left = row[0].strip().lower()
                right = row[2].strip().lower()
                if left in ("allow hidden", "allow disable"):
                    Filter = left if right in ("yes", "true", "ok", "1", "enable", "enabled") else Filter
                elif left == "wait":
                    element_wait = float(right)
                elif left == "text filter":
                    text_filter_cond = right in ("yes", "true", "ok", "enable", "1", "enabled")
            elif row[1].strip().lower().startswith("sr"):
                shadow_root_ds.append([row[0], row[1], row[2]])
            else:
                element_ds.append([row[0], row[1], row[2]])

        if single_attempt:
            element_wait = 0

        if len(shadow_root_ds) > 0:
            return shadow_root_elements(shadow_root_ds, element_ds, Filter, element_wait, return_all_elements)

        if get_parameter != "":

            result = sr.parse_variable(get_parameter)
            result = CommonUtil.ZeuZ_map_code_decoder(result)   # Decode if this is a ZeuZ_map_code
            if result not in failed_tag_list:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Returning saved element '%s' from shared variables"
                    % get_parameter,
                    1,
                )
                return result
            else:
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Element named '%s' not found in shared variables" % get_parameter,
                    3,
                )
                return "zeuz_failed"

        if driver_type == "pyautogui":
            result = _pyautogui(step_data_set)
            if save_parameter != "":  # save element to a variable
                sr.Set_Shared_Variables(save_parameter, result)
            return result

        # here we switch driver if we need to
        _switch(step_data_set)
        index_number = _locate_index_number(step_data_set)
        element_query, query_type = _construct_query(step_data_set, web_element_object)
        CommonUtil.ExecLog(sModuleInfo, f"To locate the Element we used {query_type}:\n{element_query}", 5)

        if query_type in ("xpath", "css", "unique"):
            result = _get_xpath_or_css_element(element_query, query_type, step_data_set, index_number, Filter, return_all_elements, element_wait)
            if result == "zeuz_failed" and text_filter_cond:
                result = text_filter(step_data_set, Filter, element_wait, return_all_elements)
        else:
            result = "zeuz_failed"

        """ The following code should have handled element_click_interception_exception according to doc but it cannot handle yet kept the code for rnd """
        # try:
        #     if isinstance(result, selenium.webdriver.remote.webelement.WebElement):
        #         if not EC.element_to_be_clickable(result):
        #             CommonUtil.ExecLog(sModuleInfo, "Waiting for the element to be clickable for at most %s seconds" % wait_clickable, 2)
        #         WebDriverWait(driver, wait_clickable).until(EC.element_to_be_clickable((By.XPATH, element_query)))
        # except:
        #     CommonUtil.Exception_Handler(sys.exc_info())

        if result not in failed_tag_list:
            if save_parameter != "":  # save element to a variable
                sr.Set_Shared_Variables(save_parameter, result)
            return result  # Return on pass
        elif result == "zeuz_failed" and not single_attempt:
            try:
                if len(generic_driver.find_elements(By.TAG_NAME, "iframe")) > 0:
                    CommonUtil.ExecLog(sModuleInfo, "You have Iframes in your Webpage. Try switching Iframe with \"Switch Iframe\" action", 3)
                elif len(generic_driver.find_elements(By.TAG_NAME, "frame")) > 0:
                    CommonUtil.ExecLog(sModuleInfo, "You have Frames in your Webpage. Try switching Frame with \"Switch Iframe\" action", 3)
            except:
                pass
            try:
                if CommonUtil.debug_status:
                    # CommonUtil.ExecLog(sModuleInfo, f"{generic_driver.execute_script('return document.body.outerHTML;')}", 3)
                    pass
            except:
                pass
        return "zeuz_failed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@vtimed_func("LocateElement.text_filter")
def text_filter(step_data_set, Filter, element_wait, return_all_elements, playwright_root=None):
    """
    suppose dom has <div>Hello &nbsp;World</div>
    the text will be converted to "<something unknown>Hello  world<something unknown>"
    That's why (text, element parameter, Hello  world) does not work
    But (*text, element parameter, Hello  world) works!
    So for now we don't need this python script as we have an existing solution
    """
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        mid_vals = [
            "sibling parameter",
        ]
        patterns = [
            "^sibling \d parameter$",
        ]
        temp_dataset = []
        filters = []
        for left, mid, right in step_data_set:
            l = left.strip().lower().replace("*", "")
            m = mid.strip().lower()
            if m in mid_vals:
                return "zeuz_failed"
            for pattern in patterns:
                if re.search(pattern, m):
                    return "zeuz_failed"
            if l == "text" and m == "element parameter":
                filters.append((left, mid, right))
            else:
                temp_dataset.append((left, mid, right))

        if not filters:
            return "zeuz_failed"

        index_number = _locate_index_number(temp_dataset)
        index_number = index_number if index_number is not None else 0
        CommonUtil.ExecLog(sModuleInfo, f"No Element found. Now we are trying to handle &nbsp; and <space>", 1)
        if playwright_root is not None:
            result = _playwright_get_element(
                temp_dataset + [("allow hidden", "optional parameter", str(Filter == "allow hidden"))],
                playwright_root, return_all_elements=True, element_wait=element_wait,
            )
        else:
            element_query, query_type = _construct_query(temp_dataset)
            CommonUtil.ExecLog(sModuleInfo, f"To locate the Element we used {query_type}:\n{element_query}", 5)
            if query_type not in ("xpath", "css", "unique"):
                return "zeuz_failed"
            result = _get_xpath_or_css_element(element_query, query_type, temp_dataset, None, Filter, True, element_wait)

        tmp_results = []
        similar_texts = []
        for element in result:
            actual_text = element.inner_text().strip() if playwright_root is not None else element.text
            for f in filters:
                if actual_text not in similar_texts and f[2].lower().replace("\xa0", "").replace(" ", "") in re.sub(r'\s+', '', actual_text.lower().replace("\xa0", "")):
                    similar_texts.append(actual_text)
                if f[0].startswith("**") and f[2].lower().replace("\xa0", " ") in actual_text.lower().replace("\xa0", " "):
                    break
                elif f[0].startswith("*") and f[2].replace("\xa0", " ") in actual_text.replace("\xa0", " "):
                    break
                elif f[2].replace("\xa0", " ") == actual_text.replace("\xa0", " "):
                    break
            else:
                continue
            tmp_results.append(element)

        if return_all_elements:
            CommonUtil.ExecLog(sModuleInfo, f"Returning {len(tmp_results)} elements after applying Text Filter", 1)
            return tmp_results
        if len(tmp_results) == 0:
            CommonUtil.ExecLog(sModuleInfo, "Found no element after applying Text Filter", 3)
            if len(similar_texts) > 0:
                CommonUtil.ExecLog(sModuleInfo, f"These are the similar texts found in the HTML: {str(similar_texts)[1:-1]}", 3)
            return "zeuz_failed"
        selected = tmp_results[index_number]
        selected_text = selected.inner_text().strip() if playwright_root is not None else selected.text
        CommonUtil.ExecLog(sModuleInfo, f"Original text of the element is '{selected_text}'", 1)
        if len(tmp_results) == index_number + 1 == 1:
            return tmp_results[index_number]
        else:
            CommonUtil.ExecLog(sModuleInfo, f"Found {len(tmp_results)} elements after applying Text Filter. Returning the element of index {index_number}", 1)
            return tmp_results[index_number]

    except:
        return CommonUtil.Exception_Handler(sys.exc_info())


def Append(object, value, mid):
    try:
        idx = max(int(mid)-1, 0)
    except:
        idx = 0
    for i in range(len(object), idx + 1):
        object.append([])
    object[idx].append(value)
    return object


def Index(elem_list:list)->str:
    for left, mid, right in elem_list:
        if left.strip().lower() == "index":
            try:
                num = int(right.strip())
                if num >= 0:
                    return str(num+1)   # Converting 0 based idx to 1 based idx
                else:
                    if num == -1: return "last()"       # -1 to last()
                    else: return f"last(){str(num+1)}"  # -2 to last()-1
            except: return right.strip()    # returning the string as is. such as 'last()'

    return "last()"     # default is last()



def _construct_query(step_data_set, web_element_object=False):
    """
    first find out if in our dataset user is using css or xpath.  If they are using css or xpath, they cannot use any 
    other feature such as child parameter or multiple element parameter to locate the element.
    If web_element_object = True then it will generate a xpath so that find_elements can find only the child elements
    inside the given parent element
    """
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        collect_all_attribute = [x[0].strip().lower() for x in step_data_set]
        raw_css_names = ("css", "css selector", "css_selector")
        has_raw_css = any(name in collect_all_attribute for name in raw_css_names)
        has_raw_xpath = "xpath" in collect_all_attribute

        child_parameter_list = []
        element_parameter_list = []
        parent_parameter_list = []
        unique_parameter_list = []
        sibling_parameter_list = []
        following_parameter_list = []
        preceding_parameter_list = []

        for left, mid, right in step_data_set:
            mid_ = mid.replace(" ", "").lower()
            if "elementparameter" == mid_: element_parameter_list.append((left, mid, right))
            elif "uniqueparameter" == mid_: unique_parameter_list.append((left, mid, right))
            elif "parent" in mid_ and "parameter" in mid_:
                mid_ = mid_.replace("parent", "").replace("parameter", "")
                parent_parameter_list = Append(parent_parameter_list, (left, mid, right), mid_)
            elif "sibling" in mid_ and "parameter" in mid_:
                mid_ = mid_.replace("sibling", "").replace("parameter", "")
                sibling_parameter_list = Append(sibling_parameter_list, (left, mid, right), mid_)
            elif "child" in mid_ and "parameter" in mid_:
                mid_ = mid_.replace("child", "").replace("parameter", "")
                child_parameter_list = Append(child_parameter_list, (left, mid, right), mid_)
            elif "preceding" in mid_ and "parameter" in mid_:
                mid_ = mid_.replace("preceding", "").replace("parameter", "")
                preceding_parameter_list = Append(preceding_parameter_list, (left, mid, right), mid_)
            elif "following" in mid_ and "parameter" in mid_:
                mid_ = mid_.replace("following", "").replace("parameter", "")
                following_parameter_list = Append(following_parameter_list, (left, mid, right), mid_)

        child_ref_exits = len(child_parameter_list) > 0
        parent_ref_exits = len(parent_parameter_list) > 0
        sibling_ref_exits = len(sibling_parameter_list) > 0
        unique_ref_exists = len(unique_parameter_list) > 0

        if (
            unique_ref_exists
            and driver_type in ("appium", "selenium")
        ):  # for unique identifier
            return [unique_parameter_list[0][0], unique_parameter_list[0][2]], "unique"
        elif has_raw_css and not has_raw_xpath:
            # return the raw css command with css as type.  We do this so that even if user enters other data, we will ignore them.
            # here we expect to get raw css query
            return next(x[2] for x in step_data_set if x[0].strip().lower() in raw_css_names), "css"
        elif has_raw_xpath and not has_raw_css:
            # return the raw xpath command with xpath as type. We do this so that even if user enters other data, we will ignore them.
            # here we expect to get raw xpath query
            return next(x[2] for x in step_data_set if x[0].strip().lower() == "xpath"), "xpath"
        elif (
            not child_ref_exits
            and parent_ref_exits
            and not sibling_ref_exits
            and driver_type == "xml"
        ):
            """  If  There is parent but making sure no child"""
            xpath_parent_list = _construct_xpath_list(parent_parameter_list)
            parent_xpath_string = _construct_xpath_string_from_list(xpath_parent_list)
            # For xml we just put parent first and element later
            xpath_element_list = _construct_xpath_list(element_parameter_list, True)
            element_xpath_string = _construct_xpath_string_from_list(xpath_element_list)
            xpath_element_list_combined = parent_xpath_string + element_xpath_string
            return _construct_xpath_string_from_list(xpath_element_list_combined), "xpath"

        elif child_ref_exits and driver_type == "xml":
            """Currently we do not support child as reference for xml"""
            CommonUtil.ExecLog(
                sModuleInfo,
                "Currently we do not support child as reference for xml.  Please contact info@automationsolutionz.com for help",
                3,
            )
            return False, False
        elif (
            not child_ref_exits
            and not parent_ref_exits
            and not sibling_ref_exits
            and not web_element_object
        ):
            """  If  there are no child or parent as reference, then we construct the xpath differently"""
            # first we collect all rows with element parameter only
            xpath_element_list = _construct_xpath_list(element_parameter_list)
            return _construct_xpath_string_from_list(xpath_element_list), "xpath"
        elif web_element_object and driver_type in ("appium", "selenium"):
            """
            'descendant::<target element tag>[<target element attribute>]'
            """
            xpath_element_list = _construct_xpath_list(element_parameter_list)
            element_xpath_string = _construct_xpath_string_from_list(xpath_element_list)
            element_xpath_string = element_xpath_string.replace("//", "")

            full_query = "descendant::" + element_xpath_string
            return full_query, "xpath"


        '''^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^'''
        '''^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^'''

        """ //Pre_Element//following::Element[descendant::Child_1][descendant::Child_2][following::Following_Element] """

        Precedings = ""
        for preciding_param in reversed(preceding_parameter_list):
            Precedings += f"{_construct_xpath_string_from_list(_construct_xpath_list(preciding_param))[2:]}//following::"

        Element = _construct_xpath_string_from_list(_construct_xpath_list(element_parameter_list))[2:]

        Child = ""
        for child_param in child_parameter_list:
            Child += f"[descendant::{_construct_xpath_string_from_list(_construct_xpath_list(child_param))[2:]}]"

        Followings = ""
        for following_param in reversed(following_parameter_list):
            Followings = f"[following::{_construct_xpath_string_from_list(_construct_xpath_list(following_param))[2:]}{Followings}]"

        Element = f"{Element}{Child}{Followings}"

        # if sibling_ref_exits and not parent_ref_exits:
        #     CommonUtil.ExecLog(sModuleInfo, "In order to use sibling reference you need to provide a common parent that contains both Element and Sibling", 3)
        #     return False, False
        if sibling_ref_exits:
            """
            (//Sibling_1/ancestor::Parent [descendant::Element] [ (ancestor::GrandParent_1)[last()] ][ (ancestor::GrandParent_2)[last()] ][ (descendant::Sibling_2 )[last()]][ (descendant::Sibling_3)[last()] ])[last()]//Element[descendant::Child_1][descendant::Child_2]
            """
            Sibling = _construct_xpath_string_from_list(_construct_xpath_list(sibling_parameter_list[0]))[2:]
            Other_Siblings = ""
            for sibling_param in sibling_parameter_list[1:]:
                Other_Sibling = _construct_xpath_string_from_list(_construct_xpath_list(sibling_param))[2:]
                Other_Siblings += f"[descendant::{Other_Sibling}]"

            if parent_ref_exits:
                Parent = _construct_xpath_string_from_list(_construct_xpath_list(parent_parameter_list[0]))[2:]
            else:
                Parent = "*"
            GrandParents = ""
            for parent_param in reversed(parent_parameter_list[1:]):
                GrandParent = _construct_xpath_string_from_list(_construct_xpath_list(parent_param))[2:]
                idx = Index(parent_param)
                GrandParents = f"[(ancestor::{GrandParent}{GrandParents})[{idx}]]"

            idx = Index(parent_parameter_list[0]) if parent_ref_exits else "last()"
            full_query = f"(//{Precedings}{Sibling}/ancestor::{Parent}[descendant::{Element}]{GrandParents}{Other_Siblings})[{idx}]//{Element}"
            return full_query, "xpath"

        elif not sibling_ref_exits:
            """
            (//Sibling_1/ancestor::Parent [ (ancestor::GrandParent_1 [(ancestor::GrandParent_2)[last()]] )[last()] ][ (descendant::Sibling_2 )[last()]][ (descendant::Sibling_3)[last()] ])[last()]//Element[descendant::Child_1][descendant::Child_2]            
            """
            Parents = ""
            for parent_param in reversed(parent_parameter_list):
                Parent = _construct_xpath_string_from_list(_construct_xpath_list(parent_param))[2:]
                idx = Index(parent_param)
                Parents += f"[(ancestor::{Parent}{Parents})[{idx}]]"
            full_query = f"//{Precedings}{Element}{Parents}"
            return full_query, "xpath"

        CommonUtil.ExecLog(
            sModuleInfo,
            "You have entered an unsupported data set.  Please contact info@automationsolutionz.com for help",
            3,
        )
        return False, False
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def _driver_type(query_debug):
    """
    This function will find out what type of driver it is.  Query changes slightly for certain cases based on appium, selenium and xml.
    """
    driver_type = None
    # check if its Appium, selenium or XML
    try:
        driver_string = str(generic_driver)
        print(driver_string)
        if query_debug == True:
            return "debug"
        elif "selenium" in driver_string or "browser" in driver_string:
            driver_type = "selenium"
        elif "appium" in driver_string:
            driver_type = "appium"
        elif "Element" in driver_string:
            driver_type = "xml"
        elif "pyautogui" in driver_string:
            driver_type = "pyautogui"
        else:
            driver_type = None
        return driver_type
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def _construct_xpath_list(parameter_list, add_dot=False):
    """
    This function constructs the raw data from step data into a xpath friendly format but in a list
    """
    try:
        # Setting the list empty
        element_main_body_list = []
        # these are special cases where we cannot treat their attribute as any other attribute such as id, class and so on...
        excluded_attribute = [
            "**text", "*text", "text",
            "tag",
            "css",
            "index",
            "xpath",
            "switch frame",
            "switch window",
            "switch alert",
            "switch active",
        ]
        for each_data_row in parameter_list:
            attribute = each_data_row[0].strip()
            attribute_value = each_data_row[2]
            quote = "'" if '"' in attribute_value else '"'

            if attribute == "text" and driver_type in ("selenium", "xml"):  # exact search
                text_value = f'[text()={quote}{attribute_value}{quote}]'
                element_main_body_list.append(text_value)
            elif attribute == "*text" and driver_type in ("selenium", "xml"):  # partial search
                text_value = f'[contains(text(),{quote}{attribute_value}{quote})]'
                element_main_body_list.append(text_value)
            elif attribute == "**text" and driver_type in ("selenium", "xml"):  # partial search + ignore case
                text_value = f'[contains(translate(text(),"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz"),{quote}{attribute_value.lower()}{quote})]'
                element_main_body_list.append(text_value)

            elif attribute == "text" and driver_type == "appium":  # exact search
                current_context = generic_driver.context
                if "WEB" in current_context:
                    text_value = f'[text()={quote}{attribute_value}{quote}]'
                else:
                    text_value = f'[@text={quote}{attribute_value}{quote}]'
                element_main_body_list.append(text_value)
            elif attribute == "**text" and driver_type == "appium":  # partial search + ignore case
                text_value = f"[contains(translate(@text,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),{quote}{attribute_value.lower()}{quote})]"
                current_context = generic_driver.context
                element_main_body_list.append(text_value)
            elif attribute == "*text" and driver_type == "appium":  # partial search
                current_context = generic_driver.context
                if "WEB" in current_context:
                    text_value = f'[contains({attribute.split("*")[1]}(),{quote}{attribute_value}{quote})]'
                else:
                    text_value = f'[contains(@{attribute.split("*")[1]},{quote}{attribute_value}{quote})]'
                element_main_body_list.append(text_value)

            elif attribute not in excluded_attribute and "*" not in attribute:  # exact search
                other_value = f'[@{attribute}={quote}{attribute_value}{quote}]'
                element_main_body_list.append(other_value)
            elif attribute not in excluded_attribute and "**" in attribute:  # partial search + ignore case
                if driver_type == "appium":
                    other_value = f"[contains(translate(@{attribute.split('**')[1]},'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),{quote}{attribute_value.lower()}{quote})]"
                else:
                    other_value = f"[contains(translate(@{attribute.split('**')[1]},'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),{quote}{attribute_value.lower()}{quote})]"
                element_main_body_list.append(other_value)
            elif attribute not in excluded_attribute and "*" in attribute:  # partial search
                if driver_type == "appium":
                    other_value = f'[contains(@{attribute.split("*")[1]},{quote}{attribute_value}{quote})]'
                else:
                    other_value = f'[contains(@{attribute.split("*")[1]},{quote}{attribute_value}{quote})]'
                element_main_body_list.append(other_value)

        # we do the tag on its own
        # tag_was_given = any("tag" in s for s in parameter_list)
        if "tag" in [x[0] for x in parameter_list]:
            tag_item = "//" + [x for x in parameter_list if "tag" in x][0][2]
        else:
            tag_item = "//*"
        if add_dot != False and driver_type != "xml":
            tag_item = "." + tag_item
        element_main_body_list.append(tag_item)
        # We need to reverse the list so that tag comes at the begining
        return list(reversed(element_main_body_list))
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def _construct_xpath_string_from_list(xpath_list):
    """
    in this function, we simply take the list and construct the actual query in string
    """
    try:
        xpath_string_format = ""
        for each in xpath_list:
            xpath_string_format = xpath_string_format + each
        return xpath_string_format
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


@vtimed_func("LocateElement._switch", min_seconds=0.05)
def _switch(step_data_set):
    "here we switch the global driver to any of the switch call"
    try:
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
        # find if frame switch is there.  If user enters more than one frame, it will ignore
        # user should enter multiple frame in this order parent > child > grand child ... and so on
        if "switch frame" in [x[0] for x in step_data_set]:
            generic_driver.switch_to.default_content()
            CommonUtil.ExecLog(
                sModuleInfo,
                "This method of 'switch frame' is deprecated and will be removed at a later period.\n" +
                "Please use our new action 'Switch iframe' to get updated features",
                2)
            frame_switch = [x for x in step_data_set if "switch frame" == x[0]][0][2]
            # first we split by > and then we reconstruct the list by striping trailing spaces
            frame_switch_list = [(x.strip()) for x in (frame_switch.split(">"))]
            # we switch each frame in order
            for each_frame in frame_switch_list:
                CommonUtil.ExecLog(sModuleInfo, "switching frame; %s" % each_frame, 1)
                # switch by index.  If index of iframe is provided, then we need to convert to int
                check_if_index = ["0", "1", "2", "3", "4", "5"]
                if each_frame in check_if_index:
                    each_frame = int(each_frame)
                if isinstance(each_frame, str) and each_frame.strip().lower() == "default content":
                    continue
                else:
                    generic_driver.switch_to.frame(each_frame)

            return True
            """
            # We are moving this as a dedicated action so that we do not need to keep switching windows for every action.
            # however, users will now need to perform switch to the main window when they are done with their actions for pop up window 
            elif "switch window" in [x[0] for x in step_data_set]: 
                #get the value of switch window
                window_switch = [x for x in step_data_set if 'switch window' == x[0]] [0][2]
                all_windows = generic_driver.window_handles
                window_handles_found = False
                for each in all_windows:
                    generic_driver.switch_to.window(each)
                    if  window_switch in (generic_driver.title):
                        window_handles_found = True
                        CommonUtil.ExecLog(sModuleInfo, "switched your window", 1)
                        break
                if window_handles_found == False:
                    CommonUtil.ExecLog(sModuleInfo, "unable to switch your window", 3)
                    return False
                else:
                    return True
            """

        elif "switch alert" in [x[0] for x in step_data_set]:
            generic_driver.switch_to_alert()
            CommonUtil.ExecLog(sModuleInfo, "switching to alert", 1)
            return True
        elif "switch active" in [x[0] for x in step_data_set]:
            CommonUtil.ExecLog(sModuleInfo, "switching to active element", 1)
            generic_driver.switch_to_active_element()
            return True
        else:
            return True
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


# def auto_scroll_appium(data_set, element_query):
#     """
#     To auto scroll to an element which is scrollable, won't work if no scrollable element is present
#     """
#     global generic_driver
#     all_matching_elements_visible_invisible = []
#     sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME
#     scrollable_element = generic_driver.find_elements_by_android_uiautomator("new UiSelector().scrollable(true)")
#     auto_scroll = False
#     inset = 0.1
#     position = 0.5
#     for left, mid, right in data_set:
#         left = left.strip().lower()
#         mid = mid.strip().lower()
#         right = right.replace("%", "").replace(" ", "").lower()
#         if "scroll parameter" in mid and left == "auto scroll" and right in ("yes", "ok", "enable", "true"):
#             auto_scroll = True
#     if auto_scroll == False :
#         return []

#     if len(scrollable_element) == 0:
#         return []
#     elif len(scrollable_element) > 1:
#         CommonUtil.ExecLog(sModuleInfo, 'Multiple scrollable page found. So Auto scroll will not respond. Please use "Scroll to an element" action if you need scroll to find that element', 2)
#         return []

#     height = scrollable_element[0].size["height"]
#     width = scrollable_element[0].size["width"]
#     xstart_location = scrollable_element[0].location["x"]  # Starting location of the x-coordinate of scrollable element
#     ystart_location = scrollable_element[0].location["y"]  # Starting location of the y-coordinate of scrollable element
#     max_try = 10
#     direction = "up" if height > width else "left"
#     swipe_speed = None

#     try:
#         for left, mid, right in data_set:
#             left = left.strip().lower()
#             mid = mid.strip().lower()
#             right = right.replace("%", "").replace(" ", "").lower()
#             if "scroll parameter" in mid:
#                 if left == "direction" and right in ("up", "down", "left", "right"):
#                     direction = right
#                 elif left == "swipe speed":
#                     swipe_speed = float(right) / 1000.00
#                 elif left == "inset":
#                     inset = float(right) / 100.0
#                 elif left == "position":
#                     position = float(right) / 100.0
#                 elif left == "max try":
#                     max_try = float(right)
#     except:
#         CommonUtil.Exception_Handler(sys.exc_info(), None, "Unable to parse data. Please write data in correct format")
#         return []

#     if direction == "up":
#         tmp = 1.0 - inset
#         new_height = round(tmp * height)
#         new_width = round(position * width)
#         x1 = xstart_location + new_width
#         x2 = x1
#         y1 = ystart_location + new_height - 1
#         y2 = ystart_location
#         if swipe_speed is None:
#             duration = new_height * 0.0032
#         else:
#             duration = new_height * swipe_speed
#     elif direction == "down":
#         tmp = 1.0 - inset
#         new_height = round(tmp * height)
#         new_width = round(position * width)
#         x1 = xstart_location + new_width
#         x2 = x1
#         y1 = ystart_location + 1
#         y2 = ystart_location + new_height
#         if swipe_speed is None:
#             duration = new_height * 0.0032
#         else:
#             duration = new_height * swipe_speed
#     elif direction == "left":
#         tmp = 1.0 - inset
#         new_width = round(tmp * width)
#         new_height = round(position * height)
#         x1 = xstart_location + new_width - 1
#         x2 = xstart_location
#         y1 = ystart_location + new_height
#         y2 = y1
#         if swipe_speed is None:
#             duration = new_width * 0.0032
#         else:
#             duration = new_width * swipe_speed

#     elif direction == "right":
#         tmp = 1.0 - inset
#         new_width = round(tmp * width)
#         new_height = round(position * height)
#         x1 = xstart_location + 1
#         x2 = xstart_location + new_width
#         y1 = ystart_location + new_height
#         y2 = y1
#         if swipe_speed is None:
#             duration = new_width * 0.0032
#         else:
#             duration = new_width * swipe_speed
#     else:
#         CommonUtil.ExecLog(sModuleInfo, "Direction should be among up, down, right or left", 3)
#         return []

#     try:
#         CommonUtil.ExecLog(sModuleInfo, "Auto scrolling with the following scroll parameter:\n" +
#            "Max_try: %s, Direction: %s, Duration of a swipe: %s second, Inset: %s, Position:%s\n" % (max_try, direction, duration, inset*100, position*100) +
#            "Calculated Coordinate: (%s,%s) to (%s,%s)" % (x1, y1, x2, y2), 1)
#         i = 0
#         while i < max_try:
#             # We will try to match the outerHTML of the scrollable element to determine the end of the scroll.
#             page_src = tostring(fromstring(generic_driver.page_source).findall('.//*[@scrollable="true"]')[0]).decode()
#             generic_driver.swipe(x1, y1, x2, y2, duration * 1000)  # duration seconds to milliseconds
#             all_matching_elements_visible_invisible = generic_driver.find_elements(By.XPATH, element_query)
#             if page_src == tostring(fromstring(generic_driver.page_source).findall('.//*[@scrollable="true"]')[0]).decode() or len(all_matching_elements_visible_invisible) != 0:
#                 return all_matching_elements_visible_invisible
#             i += 1
#         return all_matching_elements_visible_invisible

#     except Exception:
#         CommonUtil.Exception_Handler(sys.exc_info(), None, "Error could not auto scroll")
#         return []

@vtimed_func("LocateElement.auto_scroll_appium")
def auto_scroll_appium(data_set, element_query):
    """
    Cross-platform auto scroll to a scrollable element to find a matching element.
    Supports Android, iOS, and macOS.
    """
    global generic_driver
    all_matching_elements_visible_invisible = []
    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    platform = generic_driver.capabilities.get("platformName", "").lower()

    try:
        # Find scrollable element differently per platform
        if platform == "android":
            scrollable_elements = generic_driver.find_elements(
                AppiumBy.ANDROID_UIAUTOMATOR, "new UiSelector().scrollable(true)"
            )
            if not scrollable_elements:
                return []
            scrollable_element = scrollable_elements[0]
        else:
            scrollable_element = generic_driver.find_element(By.XPATH, "//*[@scrollable='true']")

        # Get scroll options
        auto_scroll = False
        inset = 0.5
        position = 0.5
        max_try = 10
        direction = "up"
        swipe_speed = None

        for left, mid, right in data_set:
            left = left.strip().lower()
            mid = mid.strip().lower()
            right = right.replace("%", "").replace(" ", "").lower()
            if "scroll parameter" in mid:
                if left == "auto scroll" and right in ("yes", "ok", "enable", "true"):
                    auto_scroll = True
                elif left == "direction" and right in ("up", "down", "left", "right"):
                    direction = right
                elif left == "swipe speed":
                    swipe_speed = float(right) / 1000.0
                elif left == "inset":
                    inset = float(right) / 100.0
                elif left == "position":
                    position = float(right) / 100.0
                elif left == "max try":
                    max_try = float(right)

        if not auto_scroll:
            return []

        # Coordinates
        height = scrollable_element.size["height"]
        width = scrollable_element.size["width"]
        xstart_location = scrollable_element.location["x"]
        ystart_location = scrollable_element.location["y"]

        if direction == "up":
            tmp = 1.0 - inset
            new_height = round(tmp * height)
            new_width = round(position * width)
            x1 = xstart_location + new_width
            x2 = x1
            y1 = ystart_location + new_height - 1
            y2 = ystart_location
            duration = new_height * (swipe_speed if swipe_speed else 0.0032)
        elif direction == "down":
            tmp = 1.0 - inset
            new_height = round(tmp * height)
            new_width = round(position * width)
            x1 = xstart_location + new_width
            x2 = x1
            y1 = ystart_location + 1
            y2 = ystart_location + new_height
            duration = new_height * (swipe_speed if swipe_speed else 0.0032)
        elif direction == "left":
            tmp = 1.0 - inset
            new_width = round(tmp * width)
            new_height = round(position * height)
            x1 = xstart_location + new_width - 1
            x2 = xstart_location
            y1 = ystart_location + new_height
            y2 = y1
            duration = new_width * (swipe_speed if swipe_speed else 0.0032)
        elif direction == "right":
            tmp = 1.0 - inset
            new_width = round(tmp * width)
            new_height = round(position * height)
            x1 = xstart_location + 1
            x2 = xstart_location + new_width
            y1 = ystart_location + new_height
            y2 = y1
            duration = new_width * (swipe_speed if swipe_speed else 0.0032)
        else:
            CommonUtil.ExecLog(sModuleInfo, "Invalid direction", 3)
            return []

        # Begin scroll loop
        i = 0
        while i < max_try:
            try:
                all_matching_elements_visible_invisible = generic_driver.find_elements(By.XPATH, element_query)
                if all_matching_elements_visible_invisible:
                    return all_matching_elements_visible_invisible

                if platform == "android":
                    generic_driver.swipe(x1, y1, x2, y2, duration * 1000)
                elif platform == "ios":
                    generic_driver.execute_script("mobile: dragFromToForDuration", {
                        "duration": duration,
                        "fromX": x1,
                        "fromY": y1,
                        "toX": x2,
                        "toY": y2
                    })
                elif platform == "mac":
                    generic_driver.execute_script("macos: scroll", {
                        "elementId": scrollable_element.id,
                        "direction": direction
                    })
                else:
                    CommonUtil.ExecLog(sModuleInfo, f"Unsupported platform: {platform}", 2)
                    return []

                time.sleep(0.5)
                i += 1
            except Exception as e:
                CommonUtil.ExecLog(sModuleInfo, f"Scroll attempt failed: {str(e)}", 2)
                break

        return all_matching_elements_visible_invisible

    except Exception:
        CommonUtil.Exception_Handler(sys.exc_info(), None, "Error during auto scroll")
        return []


@vtimed_func("LocateElement._get_xpath_or_css_element")
def _get_xpath_or_css_element(element_query, css_xpath,data_set, index_number=None, Filter="", return_all_elements=False, element_wait=None):
    """
    Here, we actually execute the query based on css/xpath and then analyze if there are multiple.
    If we find multiple we give warning and send the first one we found.
    We also consider if user sent index. If they did, we send them the index they provided
    If return_all_elements = True then we return all elements.
    """
    global generic_driver
    try:
        all_matching_elements_visible_invisible = False
        sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

        exception_cnd = False
        if element_wait is None:
            element_wait = int(sr.Get_Shared_Variables("element_wait"))
        end = time.time() + element_wait
        poll_count = 0
        find_secs = 0.0
        filter_secs = 0.0

        while True:
            poll_count += 1
            if css_xpath == "unique" and (driver_type == "appium" or driver_type == "selenium"):  # for unique id
                try:
                    unique_key = element_query[0]
                    unique_value = element_query[1]
                    t_find = time.perf_counter()
                    if driver_type == "appium" and (
                        unique_key == "accessibility id"
                        or unique_key == "accessibility-id"
                        or unique_key == "content-desc"
                        or unique_key == "content desc"
                    ):  # content-desc for android, accessibility id for iOS
                        unique_element = generic_driver.find_element_by_accessibility_id(unique_value)
                    elif unique_key == "id" or (driver_type == "appium" and (unique_key == "resource id" or unique_key == "resource-id" or unique_key == "name")):  # name for iOS
                        unique_element = generic_driver.find_element(By.ID, unique_value)
                    elif unique_key == "name":
                        unique_element = generic_driver.find_element(By.NAME, unique_value)
                    elif unique_key == "class":
                        unique_element = generic_driver.find_element(By.CLASS_NAME, unique_value)
                    elif unique_key == "tag":
                        unique_element = generic_driver.find_element(By.TAG_NAME, unique_value)
                    elif unique_key == "css":
                        unique_element = generic_driver.find_element(By.CSS_SELECTOR, unique_value)
                    elif unique_key == "xpath":
                        unique_element = generic_driver.find_element(By.XPATH, unique_value)
                    elif unique_key in ["text", "*text"]:
                        if driver_type == "appium":
                            if unique_key == "text":
                                unique_element = generic_driver.find_element(By.XPATH, '//*[@text="%s"]' % unique_value)
                            else:
                                unique_element = generic_driver.find_element(By.XPATH, '//*[contains(@text,"%s")]' % unique_value)
                        else:
                            if unique_key == "text":
                                unique_element = generic_driver.find_element(By.XPATH, '//*[text()="%s"]' % unique_value)
                            else:
                                unique_element = generic_driver.find_element(By.XPATH, '//*[contains(text(),"%s")]' % unique_value)
                    else:
                        if "*" in unique_key:
                            unique_key = unique_key[1:]  # drop the asterisk
                            unique_element = generic_driver.find_element(By.XPATH, "//*[contains(@%s,'%s')]" % (unique_key, unique_value))
                        else:
                            unique_element = generic_driver.find_element(By.XPATH, "//*[@%s='%s']" % (unique_key, unique_value))
                    find_secs += time.perf_counter() - t_find
                    if _VERBOSE:
                        vlog(
                            f"_get_xpath_or_css_element unique ok polls={poll_count} "
                            f"find={find_secs:.3f}s wait={element_wait}"
                        )
                    return unique_element
                except Exception as e:
                    find_secs += time.perf_counter() - t_find
                    exception_cnd = True
                    if element_wait == 0:
                        return "zeuz_failed"
                    continue
            elif css_xpath == "xpath" and driver_type != "xml":
                t_find = time.perf_counter()
                all_matching_elements_visible_invisible = generic_driver.find_elements(By.XPATH, element_query)
                find_secs += time.perf_counter() - t_find
            elif css_xpath == "xpath" and driver_type == "xml":
                t_find = time.perf_counter()
                all_matching_elements_visible_invisible = generic_driver.xpath(element_query)
                find_secs += time.perf_counter() - t_find
            elif css_xpath == "css":
                t_find = time.perf_counter()
                all_matching_elements_visible_invisible = generic_driver.find_elements(By.CSS_SELECTOR, element_query)
                find_secs += time.perf_counter() - t_find

            t_filter = time.perf_counter()
            all_matching_elements = filter_elements(all_matching_elements_visible_invisible, Filter)
            filter_secs += time.perf_counter() - t_filter
            if all_matching_elements:
                break
            if time.time() > end:
                break
        # end of while loop

        if _VERBOSE:
            match_n = len(all_matching_elements_visible_invisible) if all_matching_elements_visible_invisible else 0
            vlog(
                f"_get_xpath_or_css_element {css_xpath} polls={poll_count} matches={match_n} "
                f"find={find_secs:.3f}s filter={filter_secs:.3f}s wait={element_wait}"
            )

        if exception_cnd:
            return "zeuz_failed"

        if driver_type == "appium" and index_number is not None and index_number > 0 and len(all_matching_elements_visible_invisible) == 0:
            CommonUtil.ExecLog(sModuleInfo, "Element not found and we do not support Auto Scroll when index is provided", 2)
        elif driver_type == "appium" and len(all_matching_elements_visible_invisible) == 0:
            all_matching_elements_visible_invisible = auto_scroll_appium(data_set, element_query)
            all_matching_elements = filter_elements(all_matching_elements_visible_invisible, Filter)

        if Filter == "allow hidden":
            displayed_len = len(filter_elements(all_matching_elements_visible_invisible, ""))
            hidden_len = len(all_matching_elements_visible_invisible) - displayed_len
        else:
            displayed_len = len(all_matching_elements)
            hidden_len = len(all_matching_elements_visible_invisible) - displayed_len

        if return_all_elements:
            if Filter == "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and %s displayed elements. Returning all of them"
                    % (hidden_len, displayed_len),
                    1
                )
            else:
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and %s displayed elements. Returning %s displayed elements only"
                    % (hidden_len, displayed_len, displayed_len),
                    1
                )
            return all_matching_elements
        elif len(all_matching_elements) == 0:
            if hidden_len > 0 and Filter != "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and no displayed elements. Nothing to return.\n" % hidden_len +
                    "To get hidden elements add a row (\"allow hidden\", \"optional option\", \"yes\")",
                    3
                )
            return "zeuz_failed"
        elif len(all_matching_elements) == 1 and index_number is None:
            if hidden_len > 0 and Filter != "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and %s displayed elements. Returning the displayed element only\n" % (hidden_len, displayed_len) +
                    "To get hidden elements add a row (\"allow hidden\", \"optional option\", \"yes\") and also consider providing index",
                    2
                )
            elif Filter == "allow hidden":
                CommonUtil.ExecLog("", "Found %s hidden element and %s displayed element" % (hidden_len, displayed_len), 1)
            return all_matching_elements[0]
        elif len(all_matching_elements) > 1 and index_number is None:
            if hidden_len > 0 and Filter != "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and %s displayed elements. Returning the first displayed element only\n" % (hidden_len, displayed_len) +
                    "To get hidden elements add a row (\"allow hidden\", \"optional option\", \"yes\") and also consider providing index",
                    2
                )
            elif Filter != "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s displayed elements. Returning the first displayed element only. Consider providing index" % displayed_len,
                    2
                )
            else:
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and %s displayed elements. Returning the first element only. Consider providing index" % (hidden_len, displayed_len),
                    2
                )
            return all_matching_elements[0]
        elif len(all_matching_elements) == 1 and index_number not in (-1, 0):
            if hidden_len > 0 and Filter != "allow hidden":
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Found %s hidden elements and %s displayed elements but you provided a wrong index number. Returning the only displayed element\n" % (hidden_len, displayed_len) +
                    "To get hidden elements add a row (\"allow hidden\", \"optional option\", \"yes\") and also consider providing correct index",
                    2,
                )
            elif Filter != "allow hidden":
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Found 0 hidden elements and %s displayed elements but you provided a wrong index number. Returning the only displayed element\n" % displayed_len,
                    2,
                )
            elif Filter == "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden element and %s displayed element but you provided a wrong index number. Returning the only element" % (hidden_len, displayed_len),
                    2
                )
            return all_matching_elements[0]
        elif len(all_matching_elements) == 1 and index_number in (-1, 0):
            if hidden_len > 0 and Filter != "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and %s displayed elements. Returning the displayed element of index %s\n" % (hidden_len, displayed_len, index_number) +
                    "To get hidden elements add a row (\"allow hidden\", \"optional option\", \"yes\")",
                    1
                )
            elif Filter != "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found 0 hidden elements and %s displayed elements. Returning the displayed element of index %s" % (displayed_len, index_number),
                    1
                )
            elif Filter == "allow hidden":
                CommonUtil.ExecLog(
                    "",
                    "Found %s hidden elements and %s displayed elements. Returning the element of index %s" % (hidden_len, displayed_len, index_number),
                    1
                )
            return all_matching_elements[0]
        elif len(all_matching_elements) > 1 and index_number is not None:
            # if (len(all_matching_elements) - 1) < abs(index_number):
            if -len(all_matching_elements) <= index_number < len(all_matching_elements):
                if hidden_len > 0 and Filter != "allow hidden":
                    CommonUtil.ExecLog(
                        "",
                        "Found %s hidden elements and %s displayed elements. Returning the displayed element of index %s\n" % (hidden_len, displayed_len, index_number) +
                        "To get hidden elements add a row (\"allow hidden\", \"optional option\", \"yes\")",
                        1
                    )
                elif Filter != "allow hidden":
                    CommonUtil.ExecLog(
                        "",
                        "Found 0 hidden elements and %s displayed elements. Returning the displayed element of index %s" % (displayed_len, index_number),
                        1
                    )
                else:
                    CommonUtil.ExecLog(
                        "",
                        "Found %s hidden elements and %s displayed elements. Returning the element of index %s" % (hidden_len, displayed_len, index_number),
                        1
                    )
                return all_matching_elements[index_number]
            else:
                if hidden_len > 0 and Filter != "allow hidden":
                    CommonUtil.ExecLog(
                        "",
                        "Found %s hidden elements and %s displayed elements. Index exceeds the number of displayed elements found\n" % (hidden_len, displayed_len) +
                        "To get hidden elements add a row (\"allow hidden\", \"optional option\", \"yes\") and also consider providing correct index",
                        3
                    )
                elif Filter != "allow hidden":
                    CommonUtil.ExecLog(
                        "",
                        "Found 0 hidden elements and %s displayed elements. Index exceeds the number of displayed elements found" % displayed_len,
                        3
                    )
                else:
                    CommonUtil.ExecLog(
                        "",
                        "Found %s hidden elements and %s displayed elements. Index exceeds the number of elements found" % (hidden_len, displayed_len),
                        3
                    )
                return "zeuz_failed"
        else:
            return "zeuz_failed"
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())
        # Don't want to show error messages from here, especially for wait_for_element()
        # CommonUtil.ExecLog(sModuleInfo, "Exception caught - %s" % str(sys.exc_info()), 0)
        # return "zeuz_failed"


@vtimed_func("LocateElement.filter_elements", min_seconds=0.1)
def filter_elements(all_matching_elements_visible_invisible, Filter):
    bypass = str(sr.Get_Shared_Variables("zeuz_bypass_hidden_check", log=False)).strip().lower()
    if bypass in ("yes", "true", "ok", "enable", "1", "enabled"):
        return all_matching_elements_visible_invisible

    # visible, enable
    all_matching_elements = []
    try:
        if Filter != "allow hidden":
            for each in all_matching_elements_visible_invisible:
                try:
                    if each.is_displayed():
                        all_matching_elements.append(each)
                except:
                    pass
            return all_matching_elements
        else:
            return all_matching_elements_visible_invisible
    except Exception as e:
        CommonUtil.Exception_Handler(sys.exc_info())
        all_matching_elements = []
        return all_matching_elements


def _locate_index_number(step_data_set):
    """
    Check if index exists, if it does, get the index value.
    if we cannot convert index to integer, set it to None
    """
    try:
        for left, mid, right in step_data_set:
            l = left.strip().lower()
            m = mid.strip().lower()
            if l == "index" and m == "element parameter":
                return int(right.strip())
        return None
    except Exception:
        CommonUtil.Exception_Handler(sys.exc_info(), None, "Index = 0 is set")
        return None


def _is_playwright_object(value):
    module = type(value).__module__
    return module.startswith("playwright.") and hasattr(value, "locator")


def _playwright_css(rows):
    """CSS for shadow-host traversal; Playwright pierces open roots natively."""
    parts = []
    tag = "*"
    for left, _middle, right in rows:
        key = left.strip().lower()
        if key == "tag":
            tag = right.strip()
        elif key in ("css", "css selector", "css_selector"):
            return right.strip()
        elif key not in ("index", "text", "*text", "**text", "xpath"):
            attr = key.lstrip("*")
            escaped = right.replace("\\", "\\\\").replace('"', '\\"')
            operator = "*=" if "*" in key else "="
            flag = " i" if key.startswith("**") else ""
            parts.append(f'[{attr}{operator}"{escaped}"{flag}]')
    return tag + "".join(parts)


def _playwright_is_visible(locator):
    # Selenium treats a zero-sized container as displayed when it has visible children.
    return locator.is_visible() or locator.locator(":visible").count() > 0


def _playwright_wait_probe(root, rows):
    """A missing target class rules out a generated XPath during wait disable."""
    if not any(key == "wait disable" and mid == "action" for key, mid, _ in rows):
        return None
    for key, mid, value in rows:
        if (mid == "element parameter" and key in ("class", "*class")
                and re.fullmatch(r"[\w-]+", value)):
            # Like XPath, stay in the light DOM. A hit still needs the original
            # locator for parent constraints, visibility and index selection.
            return root.locator(f'css:light=[class*="{value}"]')
    return None


@vtimed_func("LocateElement._playwright_get_element")
def _playwright_get_element(step_data_set, root, return_all_elements=False, element_wait=None):
    """Execute the existing ZeuZ locator grammar with Playwright locators."""
    try:
        save_parameter = ""
        get_parameter = ""
        allow_hidden = False
        text_filter_enabled = False
        normal_rows = []
        shadow_rows = {}

        for raw in step_data_set:
            left, middle, right = (str(raw[0]), str(raw[1]), str(raw[2]))
            mid = middle.strip().lower()
            key = left.strip().lower()
            if mid == "save parameter":
                save_parameter = "" if right == "ignore" else left
            elif mid == "get parameter":
                get_parameter = right.strip().strip("%").strip("|")
            elif mid in ("optional parameter", "optional option"):
                enabled = right.strip().lower() in ("yes", "true", "ok", "enable", "1", "enabled")
                if key == "allow hidden":
                    allow_hidden = enabled
                elif key == "wait":
                    element_wait = float(right)
                elif key == "text filter":
                    text_filter_enabled = enabled
                elif key in ("xpath", "css", "css selector", "css_selector"):
                    # Selenium accepts raw selectors in optional-parameter rows too.
                    normal_rows.append((left, middle, right))
            elif mid.startswith("sr "):
                match = re.match(r"sr\s+(\d+)(?:\s+\w+)?\s+(?:parent|element)\s+parameter", mid)
                if match:
                    shadow_rows.setdefault(int(match.group(1)), []).append((left, "element parameter", right))
            else:
                normal_rows.append((left, middle, right))

        if get_parameter:
            result = sr.parse_variable(get_parameter)
            return result if result not in failed_tag_list else "zeuz_failed"

        for level in sorted(shadow_rows):
            rows = shadow_rows[level]
            index = _locate_index_number(rows) or 0
            root = root.locator(_playwright_css(rows)).nth(index)

        raw_css = next((right for left, _middle, right in normal_rows if left.strip().lower() in ("css", "css selector", "css_selector")), None)
        raw_xpath = next((right for left, _middle, right in normal_rows if left.strip().lower() == "xpath"), None)

        global driver_type
        previous_type = driver_type
        driver_type = "selenium"  # query construction is browser-neutral XPath
        try:
            if raw_css is not None:
                query, query_type = raw_css, "css"
            elif raw_xpath is not None:
                query, query_type = raw_xpath, "xpath"
            else:
                query, query_type = _construct_query(normal_rows, _is_playwright_locator(root))
        finally:
            driver_type = previous_type

        if shadow_rows and raw_css is None and raw_xpath is None:
            locator = root.locator(_playwright_css(normal_rows))
        elif query_type == "unique":
            key, value = query
            key = key.strip().lower()
            if key in ("css", "css selector", "css_selector"):
                locator = root.locator(value)
            elif key == "xpath":
                locator = root.locator("xpath=" + value)
            elif key == "text":
                locator = root.get_by_text(value, exact=True)
            elif key == "*text":
                locator = root.get_by_text(value, exact=False)
            else:
                locator = root.locator(_playwright_css([(key, "element parameter", value)]))
        else:
            locator = root.locator(("xpath=" if query_type == "xpath" else "") + query)

        probe = None
        if query_type == "xpath" and raw_xpath is None and not shadow_rows and not _is_playwright_locator(root):
            probe = _playwright_wait_probe(root, normal_rows)
        index = None if return_all_elements else (_locate_index_number(normal_rows) or 0)
        timeout = float(element_wait if element_wait is not None else sr.Get_Shared_Variables("element_wait"))
        deadline = time.monotonic() + timeout
        while True:
            candidates = []
            absent = False
            if probe is not None:
                try:
                    absent = probe.count() == 0
                except Exception:
                    # A failed probe must never signal that an element disappeared.
                    probe = None
            for position in range(0 if absent else locator.count()):
                candidate = locator.nth(position)
                if not allow_hidden and not _playwright_is_visible(candidate):
                    continue
                shadow_text = next(
                    ((r[0].strip().lower(), r[2]) for r in normal_rows if r[0].strip().lower() in ("text", "*text", "**text")),
                    None,
                ) if shadow_rows else None
                if shadow_text:
                    mode, wanted_text = shadow_text
                    actual_text = candidate.inner_text()
                    if mode == "text" and actual_text != wanted_text:
                        continue
                    if mode == "*text" and wanted_text not in actual_text:
                        continue
                    if mode == "**text" and wanted_text.lower() not in actual_text.lower():
                        continue
                candidates.append(candidate)
                # Negative indexes and list results require the complete set.
                if index is not None and len(candidates) == index + 1:
                    break
            if candidates or time.monotonic() >= deadline:
                break
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))

        if return_all_elements:
            result = candidates
        else:
            if len(candidates) == 1 and index not in (-1, 0):
                CommonUtil.ExecLog(
                    MODULE_NAME,
                    f"Index {index} is invalid; returning the only visible element",
                    2,
                )
                index = 0
            elif not candidates or not -len(candidates) <= index < len(candidates):
                # Like Selenium, normalize text only after the ordinary lookup fails.
                if text_filter_enabled and not shadow_rows:
                    result = text_filter(
                        normal_rows, "allow hidden" if allow_hidden else "",
                        timeout, return_all_elements, playwright_root=root,
                    )
                    if result != "zeuz_failed":
                        if save_parameter:
                            sr.Set_Shared_Variables(save_parameter, result)
                        return result
                CommonUtil.ExecLog(
                    MODULE_NAME,
                    f"Unable to locate your element with given data: {locator}; "
                    f"index={index}, matches={len(candidates)}, allow_hidden={allow_hidden}",
                    3,
                )
                return "zeuz_failed"
            result = candidates[index]

        if save_parameter:
            sr.Set_Shared_Variables(save_parameter, result)
        return result
    except Exception:
        return CommonUtil.Exception_Handler(sys.exc_info())


def _is_playwright_locator(value):
    return type(value).__name__ == "Locator" and type(value).__module__.startswith("playwright.")


def _pyautogui(step_data_set):
    """ Gets coordinates for pyautogui (doesn't provide an object) """

    """ 
    Valid files:
        We do our best to find the file for the user, it can be:
            Full path. Eg: /home/user/test.png
            Local directory. Eg: test.png
            Zeuz File Attachment. Eg: test.png - The full path is in the Shared Variables under the filename

    If provided, scales image to fit currently displayed resolution, so as to provide a more accurate match 
        There are three modes of operation:
            No resolution - don't re-scale: (image, element paramater, filename.png)
            Resolution in filename - scale accordingly: (image, element paramater, filename-1920x1080.png)
            Resolution in step data - scale accordingly: (1920x1080, element paramater, filename.png)
            
    If a reference element is provided (parent/child parameter, name doens't matter), then we have three methods by which to locate the element of interest:
        Field = left, right, up, down - we'll favour any elements in this direction and return it
        Field = INDEX NUMBER - If a number is provided (>=1), we'll return the nTH element found
        Field = ANYTHING ELSE - We'll find the closest element to it
    """

    # Only used by desktop, so only import here
    import pyautogui, os.path, re

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    # Recall file attachment, if not already set
    file_attachment = []
    if sr.attachment_variables:
        file_attachment = sr.attachment_variables

    # Parse data set
    try:
        file_name = ""
        file_name_parent = ""
        resolution = ""
        direction = "all"
        index = False
        idx = 0
        confidence = 0.85
        for left, mid, right in step_data_set:
            left = left.strip().lower()
            mid = mid.strip().lower()
            if mid == "element parameter":  # Find element line
                # resolution = left  # Save the resolution of the source of the image, if provided
                if "resolution" in left:
                    resolution = right.strip().lower()
                elif "index" in left:
                    idx = int(right.strip())
                elif "confidence" in left:
                    confidence = float(right.replace("%", "").replace(" ", "").lower())/100
                else:
                    file_name = right.strip()
                    if "~" in file_name:
                        file_name = str(Path(os.path.expanduser(file_name)))

            if mid in ("child parameter", "parent parameter"):  # Find a related image, that we'll use as a reference point
                file_name_parent = right  # Save Value as the filename
                direction = left.lower().strip()  # Save Field as a possible distance or index
            elif mid == "action" and file_name == "":  # Alternative method, there is no element parameter, so filename is expected on the action line
                file_name = Path(right)  # Save Value as the filename

        # Check that we have some value
        if file_name == "":
            return "zeuz_failed"
        


        # Try to find the image file
        if file_name not in file_attachment and not os.path.exists(file_name):
            CommonUtil.ExecLog(
                sModuleInfo,
                "Could not find file attachment called %s, and could not find it locally" % file_name,
                3,
            )
            return "zeuz_failed"
        if file_name in file_attachment:
            file_name = file_attachment[file_name]  # In file is an attachment, get the full path

        if file_name_parent != "":
            if file_name_parent not in file_attachment and not os.path.exists(file_name_parent):
                CommonUtil.ExecLog(
                    sModuleInfo,
                    "Could not find file attachment called %s, and could not find it locally" % file_name_parent,
                    3,
                )
                return "zeuz_failed"
            if file_name_parent in file_attachment:
                file_name_parent = file_attachment[file_name_parent]  # In file is an attachment, get the full path

        # Now file_name should have a directory/file pointing to the correct image

        # There's a problem when running from Zeuz with encoding. pyautogui seems sensitive to it. This fixes that
        # file_name = file_name.encode('ascii')
        if file_name_parent != "":
            file_name_parent = file_name_parent.encode("ascii")

    except:
        return CommonUtil.Exception_Handler(sys.exc_info(), None, "Error parsing data set")

    # Parse direction (physical direction, index or nothing)
    if direction != "all":  # If a reference image was specified (direction would be set to a different value)
        try:
            if direction in ("left", "right", "up", "down"):  # User specified a direction to look for the element
                pass
            else:
                try:
                    direction = int(direction)  # Test if it's a number, if so, format it properly
                    index = True
                    direction -= 1  #  Offset by one, because user will set first element as one, but in the array it's element zero
                except:  # Not a number
                    direction = "all"  # Default to search all directions equally (find the closest image alement to the reference)
        except:
            return CommonUtil.Exception_Handler(sys.exc_info(), None, "Error parsing direction")

    # Find element information
    try:
        # Scale image if required
        regex = re.compile(r"(\d+)\s*x\s*(\d+)", re.IGNORECASE)  # Create regex object with expression
        match = regex.search(file_name)  # Search for resolution within filename (this is the resolution of the screen the image was captured on)
        if match is None and resolution != "":  # If resolution not in filename, try to find it in the step data
            match = regex.search(resolution)  # Search for resolution within the Field of the element paramter row (this is the resolution of the screen the image was captured on)

        if match is not None:  # Match found, so scale
            CommonUtil.ExecLog(sModuleInfo, "Scaling image (%s)" % match.group(0), 5)
            size_w, size_h = (
                int(match.group(1)),
                int(match.group(2)),
            )  # Extract width, height from match (is screen resolution of desktop image was taken on)
            file_name = _scale_image(file_name, size_w, size_h)  # Scale image element
            if file_name_parent != "":
                file_name_parent = _scale_image(file_name_parent, size_w, size_h)  # Scale parent image element

        # Find image on screen (file_name here is either an actual directory/file or a PIL image object after scaling)
        element_list = []
        start = time.time()
        while True:
            element = pyautogui.locateAllOnScreen(
                file_name, grayscale=True, confidence=confidence
            )  # Get coordinates of element. Use greyscale for increased speed and better matching across machines. May cause higher number of false-positives
            element_list = tuple(element)
            if element_list or time.time() > start + int(sr.Get_Shared_Variables("element_wait")):
                break
            time.sleep(0.1)
        #         if len(tuple(tmp)) == 0: # !!! This should work, but accessing the generator causes it to lose one or more of it's results, thus causing an error when we  try to use it with a single image
        #             print ">>>>IN", element
        #             CommonUtil.ExecLog(sModuleInfo, "Image element not found", 0)
        #             return "zeuz_failed"

        ################################################################################
        ######################### ALL PIECES SET - FIND ELEMENT ########################
        ################################################################################

        # If no reference image, just return the first match
        if file_name_parent == "":
            # element_list = tuple(element)
            # First match reassigned as the only element
            element = None
            if -len(element_list) <= idx < len(element_list):
                element = element_list[idx]
            elif len(element_list) != 0:
                CommonUtil.ExecLog(sModuleInfo, "Found %s elements. Index out of range" % len(element_list), 3)

        # Reference image specified, so find the closest image element to it
        else:
            CommonUtil.ExecLog(sModuleInfo, "Locating with a reference element", 0)

            # Get coordinates of reference image
            start = time.time()
            while True:
                element_parent = pyautogui.locateOnScreen(
                    file_name_parent, grayscale=True, confidence=0.85
                )
                if element_parent or time.time() > start + int(sr.Get_Shared_Variables("element_wait")):
                    break
                time.sleep(0.1)
            if element_parent == None:
                CommonUtil.ExecLog(sModuleInfo, "Reference image not found", 0)
                return "zeuz_failed"

            # Initialize variables
            parent_centre = (
                element_parent[0] + int(element_parent[2] / 2),
                element_parent[1] + int(element_parent[3] / 2),
            )  # Calculate centre coordinates of parent
            element_result = (
                []
            )  # This will hold the best match that we've found as we check them all
            distance_new = [0, 0]  # This will hold the current distance
            distance_best = [0, 0]  # This will hold the distance for the best match

            # User provided an index number, so find the nTH element
            if index == True:
                try:
                    element = tuple(element)[direction]
                except:
                    return CommonUtil.Exception_Handler(sys.exc_info(), None, "Provided index number is invalid")

            # User provided a direction, or no indication, so try to find the element based on that
            else:
                # Loop through all found elements, and find the one that is closest to the reference image element
                for e in element:
                    # Calculate centre of image to centre of reference image
                    distance_new[0] = parent_centre[0] - (e[0] + int(e[2] / 2))
                    distance_new[1] = parent_centre[1] - (e[1] + int(e[3] / 2))

                    # Remove negavite values, depending on direction. This allows us to favour a certain direction by keeping the original number
                    if direction == "all":
                        distance_new[0] = abs(distance_new[0])  # Remove negative sign for x
                        distance_new[1] = abs(distance_new[1])  # Remove negative sign for y
                    elif direction in ("up", "down"):
                        distance_new[0] = abs(distance_new[0])  # Remove negative sign for x - we don't care about that direction
                    elif direction in ("left", "right"):
                        distance_new[1] = abs(distance_new[1])  # Remove negative sign for y - we don't care about that direction

                    # Compare distances
                    if element_result == []:  # First run, just save this as the closest match
                        element_result = e
                        distance_best = list(distance_new)  # Very important! - this must be saved with the list(), because python will make distance_best a pointer to distance_new without it, thus screwing up what we are trying to do. Thanks Python.
                    else:  # Subsequent runs, compare distances
                        if direction == "all" and (distance_new[0] < distance_best[0] or distance_new[1] < distance_best[1]):  # If horozontal or vertical is closer than our best/closest distance that we've found thus far
                            element_result = e  # Save this element as the best match
                            distance_best = list(distance_new)  # Save the distance for further comparison
                        elif direction == "up" and (distance_new[0] < distance_best[0] or distance_new[1] > distance_best[1]):  # Favour Y direction up
                            element_result = e  # Save this element as the best match
                            distance_best = list(
                                distance_new
                            )  # Save the distance for further comparison
                        elif direction == "down" and (distance_new[0] < distance_best[0] or distance_new[1] < distance_best[1]):  # Favour Y direction down
                            element_result = e  # Save this element as the best match
                            distance_best = list(distance_new)  # Save the distance for further comparison
                        elif direction == "left" and (distance_new[0] > distance_best[0] or distance_new[1] < distance_best[1]):  # Favour X direction left
                            element_result = e  # Save this element as the best match
                            distance_best = list(distance_new)  # Save the distance for further comparison
                        elif direction == "right" and (distance_new[0] < distance_best[0] or distance_new[1] < distance_best[1]):  # Favour X direction right
                            element_result = e  # Save this element as the best match
                            distance_best = list(distance_new)  # Save the distance for further comparison

                # Whether there is one or more matches, we now have the closest image to our reference, so save the result in the common variable
                element = element_result

        # Check result
        if element is None or element in failed_tag_list or element == "":
            return "zeuz_failed"
        else:
            return element

    except:
        traceback.print_exc()
        return "zeuz_failed"


def _scale_image(file_name, size_w, size_h):
    """ This function calculates ratio and scales an image for comparison by _pyautogui() """

    sModuleInfo = inspect.currentframe().f_code.co_name + " : " + MODULE_NAME

    # Only used by desktop, so only import here
    import pyautogui
    from PIL import Image
    from decimal import Decimal

    try:
        # Open image file
        file_name = open(file_name, "rb")  # Read file into memory
        file_name = Image.open(file_name)  # Convert to PIL format

        # Read sizes
        screen_w, screen_h = pyautogui.size()  # Read screen resolution
        image_w, image_h = file_name.size  # Read the image element's actual size

        # Calculate new image size
        if size_w > screen_w:  # Make sure we create the scaling ratio in the proper direction
            ratio = Decimal(size_w) / Decimal(screen_w)  # Get ratio (assume same for height)
        else:
            ratio = Decimal(screen_w) / Decimal(size_w)  # Get ratio (assume same for height)
        size = (int(image_w * ratio), int(image_h * ratio))  # Calculate new resolution of image element

        # Scale image
        # file_name.thumbnail(size, Image.LANCZOS)  # Resize image per calculation above

        return file_name.resize(size)  # Return the scaled image object
    except:
        return CommonUtil.Exception_Handler(sys.exc_info(), None, "Error scaling image")


"""
#Sample sibling Example1:
#xpath_format = '//<sibling_tag>[<sibling_element>]/ancestor::<immediate_parent_tag>[<immediate_parent_element>]//<target_tag>[<target_element>]'

#step_data_set =  [( 'tag' , 'parent parameter' , 'tagvale' , False , False ) , ( 'id' , 'element parameter' , 'twotabsearchtextbox' , False , False ) , ( 'text' , 'selenium action' , 'Camera' , False , False ), ( 'class' , 'sibling parameter' , 'twotabsearchtextbox' , False , False ), ( 'class' , 'parent parameter' , 'twotabsearchtextbox' , False , False )]

#step_data_set = [ ( 'role' , 'element parameter' , 'checkbox' , False , False , '' ) , ( 'text' , 'sibling parameter' , 'charlie' , False , False , '' ) , ( '*class' , 'parent parameter' , 'md-table-row' , False , False , '' ) , ( 'click' , 'selenium action' , 'click' , False , False , '' ) ] 



#Sample parent and element:
#'//*[@bblocalname="deviceActivationPasswordTextBox"]/descendant::*[@type="password"]'
#step_data_set = [ ( 'typ' , 'element parameter' , 'password' , False , False , '' ) , ( 'text' , 'selenium action' , 'your password' , False , False , '' ) , ( 'bblocalname' , 'parent parameter' , 'deviceActivationPasswordTextBox' , False , False , '' ) ] 



step_data_set = [ ( '*resource-id' , 'element parameter' , 'com.assetscience.androidprodiagnostics.cellmd:id/next' , False , False ) , ( 'click' , 'appium action' , 'na' , False , False ) ]


driver = None
query_debug = True
global driver_type 
driver_type = "selenium"
global debug 
debug = True
print _construct_query (step_data_set)"""

driver_type = 'selenium'

if __name__ == "__main__":
    x,y=_construct_query([
        ['tag','parent parameter','hello//'],
        ["arial-label", 'element parameter', 'https://asdasd']
    ])
    print(x)
    CommonUtil.ExecLog(
        'sModuleInfo',
        "To locate the Element we used %s:\n%s"
        % (y, x),
        5,
    )
