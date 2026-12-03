import pytest

from Framework.Built_In_Automation.Shared_Resources import BuiltInFunctionSharedResources as sr


def test_system_chrome_requires_an_installed_browser(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "Test_Shared_Variables", lambda name: name == "dependency")
    monkeypatch.setattr(sr, "Get_Shared_Variables", lambda name: {"Browser": "Chrome"})
    from Framework.Built_In_Automation.Web.Selenium import BuiltInFunctions as actions

    monkeypatch.setattr(actions.platform, "system", lambda: "Windows")
    for root in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        monkeypatch.setenv(root, str(tmp_path))
    monkeypatch.setattr(actions.shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match="System Google Chrome"):
        actions._system_chrome_binary()

    chrome = tmp_path / "Google/Chrome/Application/chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch(mode=0o755)
    assert actions._system_chrome_binary() == str(chrome)
