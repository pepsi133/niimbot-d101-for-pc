"""The whole driver against the fake printer. D101_TEST_CUPS=1 adds a real CUPS queue (needs sudo)."""

import os
import re
import shutil
import struct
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
FAKE_PORT, APP_PORT, OFF_PORT = 8199, 8111, 8198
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


# Windows sends its jobs as raster data, and sends no Cancel-Job before it has the answer to Send-Document.
# Only the PAPPL of the Windows package gives that answer before the job ends.
spools_raster = pytest.mark.skipif(
    not WINDOWS and not os.environ.get("D101_TEST_SPOOL"), reason="needs the patched PAPPL"
)


def raster(blocks=1):
    """A PWG raster page for a 50x25 mm label, with black blocks of 40x40 dots."""
    header = bytearray(1796)
    header[:9] = b"PwgRaster"
    width, height = 400, 200
    fields = {276: 203, 280: 203, 352: 142, 356: 71, 372: width, 376: height, 384: 8, 388: 8}
    for offset, value in (fields | {392: width, 400: 18, 420: 1, 452: 1}).items():
        struct.pack_into(">I", header, offset, value)
    header[1732:1750] = b"om_50x25mm_50x25mm"

    def pixels(count, grey):
        return b"".join(
            bytes([min(128, count - start) - 1, grey]) for start in range(0, count, 128)
        )

    black, white = 40 * blocks, width - 40 * blocks
    rows = b"\x4f" + pixels(width, 255)  # 80 white rows
    rows += b"\x27" + pixels(black, 0) + pixels(white, 255)  # 40 rows with blocks
    rows += b"\x4f" + pixels(width, 255)
    return b"RaS2" + bytes(header) + rows


def ipp_request(operation, queue, *attributes, data=b""):
    uri = f"ipp://localhost:{APP_PORT}/ipp/print/{queue}"
    body = struct.pack(">BBHIB", 2, 0, operation, 1, 1)
    for tag, name, value in [
        (0x47, "attributes-charset", "utf-8"),
        (0x48, "attributes-natural-language", "en"),
        (0x45, "printer-uri", uri),
        (0x42, "requesting-user-name", "tester"),
        *attributes,
    ]:
        value = struct.pack(">i", value) if tag == 0x21 else value
        value = value.encode() if isinstance(value, str) else value
        body += struct.pack(">BH", tag, len(name)) + name.encode()
        body += struct.pack(">H", len(value)) + value
    request = urllib.request.Request(
        uri.replace("ipp:", "http:"), body + b"\x03" + data, {"Content-Type": "application/ipp"}
    )
    return urllib.request.urlopen(request, timeout=20).read()


def ipp(*args, **options):
    """Send one IPP request. Returns the status and the numbers of the answer."""
    answer = ipp_request(*args, **options)
    numbers = re.findall(rb"[\x21\x23]\x00.([a-z-]+)\x00\x04(.{4})", answer, re.DOTALL)
    return int.from_bytes(answer[2:4], "big"), {
        name.decode(): int.from_bytes(value, "big") for name, value in numbers
    }


def send_raster(queue, data):
    status, job = ipp(0x05, queue, (0x42, "job-name", "raster"))  # Create-Job
    assert status == 0
    document = [
        (0x21, "job-id", job["job-id"]),
        (0x49, "document-format", "image/pwg-raster"),
        (0x22, "last-document", b"\x01"),
    ]
    status, _ = ipp(0x06, queue, *document, data=data)  # Send-Document
    assert status == 0
    return job["job-id"]


def job_state(queue, job):
    return ipp(0x09, queue, (0x21, "job-id", job))[1]["job-state"]


def state_reasons(queue):
    answer = ipp_request(0x0B, queue)  # Get-Printer-Attributes
    match = re.search(rb"printer-state-reasons\x00.([a-z-]+)", answer, re.DOTALL)
    return match and match[1].decode()


@pytest.fixture(scope="module")
def switched_off(driver):
    driver.app("add", "-d", "off", "-v", f"d101://test:{OFF_PORT}", "-m", "niimbot_d101")
    return "off"


def test_raster(driver):
    before = len(driver.jobs())
    send_raster("label", raster(3))
    wait_for(lambda: len(driver.jobs()) > before)
    assert driver.jobs()[-1] == "copies=1 density=2 label=5 height=400"
    assert abs(driver.black_dots() - 120 * 40) < 100


@spools_raster
def test_cancel_raster_jobs_while_the_printer_is_off(driver, switched_off):
    first, second = send_raster(switched_off, raster()), send_raster(switched_off, raster())
    wait_for(lambda: job_state(switched_off, first) == 5)  # processing
    wait_for(lambda: state_reasons(switched_off) == "connecting-to-device")
    for job in second, first:
        assert ipp(0x08, switched_off, (0x21, "job-id", job))[0] == 0  # Cancel-Job
        wait_for(lambda job=job: job_state(switched_off, job) == 7, 15)  # canceled
    assert state_reasons(switched_off) == "none"


@spools_raster
@pytest.mark.parametrize("restart", [False, True])
def test_waiting_raster_jobs_print_in_order_when_the_printer_is_on(
    driver, switched_off, tmp_path, restart
):
    jobs = [send_raster(switched_off, raster(blocks)) for blocks in (1, 2, 3)]
    wait_for(lambda: job_state(switched_off, jobs[0]) == 5)
    if restart:
        time.sleep(5)  # PAPPL saves its state a moment later
        driver.server.kill()  # as at a restart of Windows
        driver.server.wait()
        for socket in driver.folder.glob("*.sock"):
            socket.unlink()
        driver.start()
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    script = ROOT / "tests" / "fake_printer.py"
    fake = subprocess.Popen([sys.executable, script, str(OFF_PORT), tmp_path], env=env)
    try:
        for job in jobs:
            wait_for(lambda job=job: job_state(switched_off, job) == 9)  # completed
        for number in 1, 2, 3:
            page = Image.open(tmp_path / f"job-{number}.pbm").convert("L")
            assert abs(page.histogram()[0] - number * 40 * 40) < 100
        assert not (tmp_path / "job-4.pbm").exists()
    finally:
        fake.kill()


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
