"""The whole driver against the fake printer. D101_TEST_CUPS=1 adds a real CUPS queue (needs sudo)."""

import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).parent.parent
WINDOWS = sys.platform == "win32"
# On Windows, driver/windows/build.ps1 -Test builds it.
APP = (
    ROOT
    / "driver"
    / ("windows/out/niimbot-d101-app-test.exe" if WINDOWS else "niimbot-d101-app-test")
)
FAKE_PORT, APP_PORT = 8199, 8111
QUEUE = "d101-e2e"


def _has_pappl():
    if WINDOWS:
        return APP.exists()
    tool = shutil.which("pkg-config")
    if not tool:
        return False
    return subprocess.run([tool, "--exists", "pappl"], check=False).returncode == 0


pytestmark = pytest.mark.skipif(not _has_pappl(), reason="needs PAPPL")


def wait_for(check, seconds=30):
    deadline = time.monotonic() + seconds
    while not (result := check()):
        assert time.monotonic() < deadline, "timeout"
        time.sleep(0.2)
    return result


def _register_port():
    """PAPPL finds its server through this key, which only an administrator can create."""
    import winreg

    with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{APP.stem}") as key:
        winreg.SetValueEx(key, "port", 0, winreg.REG_DWORD, APP_PORT)


class Driver:
    def __init__(self, folder):
        self.folder, self.log = folder, folder / "fake.log"
        # The driver keeps its settings in HOME and its socket in TMPDIR.
        self.env = dict(
            os.environ, HOME=str(folder), TMPDIR=str(folder), ASAN_OPTIONS="detect_leaks=0"
        )
        self.env.pop("XDG_CONFIG_HOME", None)
        if WINDOWS:
            self.env |= {"USERPROFILE": str(folder), "TEMP": str(folder)}
            (folder / "AppData" / "Local").mkdir(parents=True)
            _register_port()

    def app(self, *args):
        return subprocess.run(
            [APP, *args], env=self.env, capture_output=True, text=True, check=True, timeout=30
        ).stdout

    def jobs(self):
        return re.findall(r"^job \d+ (.*)$", self.log.read_text(), re.MULTILINE)

    def black_dots(self):
        """In the last job."""
        page = Image.open(self.folder / f"job-{len(self.jobs())}.pbm")
        return page.convert("L").histogram()[0]

    def start(self):
        options = [
            "-o",
            f"server-port={APP_PORT}",
            "-o",
            f"log-file={(self.folder / 'app.log').as_posix()}",
        ]
        self.server = subprocess.Popen([APP, "server", *options], env=self.env)
        wait_for(self._answers)
        # Without this socket, the next command starts a second server.
        wait_for(lambda: WINDOWS or list(self.folder.glob("*.sock")))

    def _answers(self):
        try:
            return urllib.request.urlopen(f"http://localhost:{APP_PORT}/", timeout=5).status == 200
        except OSError:
            return False

    def stop(self):
        self.server.terminate()
        self.server.wait(20)


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    if not WINDOWS:
        subprocess.run(["make", "-C", ROOT / "driver", APP.name], check=True)
    driver = Driver(tmp_path_factory.mktemp("d"))
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    script = ROOT / "tests" / "fake_printer.py"
    with open(driver.log, "w") as log:
        fake = subprocess.Popen(
            [sys.executable, script, str(FAKE_PORT), driver.folder], env=env, stdout=log
        )
    try:
        driver.start()
        driver.app("add", "-d", "label", "-v", f"d101://test:{FAKE_PORT}", "-m", "niimbot_d101")
        yield driver
        driver.stop()
    finally:
        fake.kill()
        driver.server.kill()


@pytest.fixture
def picture(tmp_path):
    image = Image.new("L", (400, 200), 255)
    ImageDraw.Draw(image).rectangle((40, 40, 199, 99), fill=0)
    image.save(tmp_path / "in.png", dpi=(203, 203))
    return tmp_path / "in.png"


def test_copies(driver, picture):
    before = len(driver.jobs())
    driver.app("submit", "-d", "label", "-o", "copies=3", str(picture))
    wait_for(lambda: len(driver.jobs()) > before)
    job = driver.jobs()[before:]
    # 50 mm at 203 dpi is 399.6 rows. PAPPL 1.3.1 rounds up, 1.4.9 rounds down.
    assert job in (
        ["copies=3 density=2 label=5 height=400"],
        ["copies=3 density=2 label=5 height=399"],
    )
    assert abs(driver.black_dots() - 160 * 60) < 800


def test_an_open_cover_holds_the_job(driver, picture):
    before = len(driver.jobs())
    (driver.folder / "cover-open").touch()
    driver.app("submit", "-d", "label", "-o", "label-density=1", str(picture))
    time.sleep(4)
    assert len(driver.jobs()) == before
    (driver.folder / "cover-open").unlink()
    wait_for(lambda: len(driver.jobs()) > before)
    assert "density=1" in driver.jobs()[-1]


def test_calibrate_on_the_web_page(driver):
    page = f"http://localhost:{APP_PORT}/label/calibrate"
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    session = re.search(r'name="session" value="([^"]*)"', browser.open(page).read().decode())[1]
    form = urllib.parse.urlencode({"session": session, "kind": "auto"}).encode()
    browser.open(page, form).read()
    wait_for(lambda: "calibrate" in driver.log.read_text())


def test_the_printer_is_still_there_after_a_restart(driver):
    driver.stop()
    driver.start()
    assert "label" in driver.app("printers")


@pytest.mark.skipif(not os.environ.get("D101_TEST_CUPS"), reason="needs D101_TEST_CUPS=1")
def test_cups(driver, picture):
    before = len(driver.jobs())
    uri = f"ipp://localhost:{APP_PORT}/ipp/print/label"
    lpadmin = ["sudo", "-n", "lpadmin"]
    subprocess.run([*lpadmin, "-p", QUEUE, "-E", "-v", uri, "-m", "everywhere"], check=True)
    try:
        # A color PDF, like the ones from office programs.
        document = driver.folder / "in.pdf"
        Image.open(picture).convert("RGB").save(document, resolution=203)
        options = ["-n", "2", "-o", "media=om_50x25mm_50x25mm"]
        subprocess.run(["lp", "-d", QUEUE, *options, str(document)], check=True)
        wait_for(lambda: len(driver.jobs()) > before, 150)
        assert len(driver.jobs()) == before + 1
        assert driver.jobs()[-1].startswith("copies=2 density=2")
        assert abs(driver.black_dots() - 160 * 60) < 800
    finally:
        subprocess.run([*lpadmin, "-x", QUEUE], check=False)
