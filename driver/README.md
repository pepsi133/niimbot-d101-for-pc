# Driver for Linux and Windows: niimbot-d101-app

A printer application (an IPP printer on localhost) built on [PAPPL](https://github.com/michaelrsweet/pappl).
The system sees a normal driverless printer, so any program can print.

## Install on Linux

For Debian 13, Ubuntu 24.04 and Ubuntu 26.04 (amd64). Download both `.deb` files from the
[latest release](https://github.com/pepsi133/niimbot-d101-for-pc/releases/latest). In the download folder, run:

```
sudo apt install ./niimbot-d101_*_all.deb ./niimbot-d101-driver_*_amd64.deb
systemctl --user daemon-reload
systemctl --user start niimbot-d101-app
```

`niimbot-d101` is the command line tool, and `niimbot-d101-driver` is the driver. You can install only one of them.

The driver runs as your user, starts when you log in, and listens only on localhost. To let it run without a login, use
`sudo loginctl enable-linger $USER`. Only one user at a time can run it.

To build the packages yourself, run this in the folder of this repository. A build on Ubuntu 24.04 works on all three systems.

```
sudo apt install build-essential
sudo apt build-dep .
dpkg-buildpackage -us -uc -b
```

On other systems with PAPPL 1.3 or 1.4, use `make -C driver` and `sudo make -C driver install`. Then run
`systemctl --user daemon-reload` and `systemctl --user enable --now niimbot-d101-app`.

Pair the printer (see the main `README.md`). Then add it. `devices` prints the address to use, without colons. It can also
list other printers in your network. Use the line that starts with `d101://`:

```
niimbot-d101-app devices
niimbot-d101-app add -d label -v d101://001122334455 -m niimbot_d101
sudo lpadmin -p label -E -v ipp://localhost:8101/ipp/print/label -m everywhere
lp -d label -o media=om_50x25mm_50x25mm document.pdf
```

Programs now show a printer with the name *label*. Choose the label size as the paper size.

To remove it: `sudo lpadmin -x label`, `systemctl --user stop niimbot-d101-app` and
`sudo apt purge niimbot-d101-driver` (or `sudo make -C driver uninstall`).

## Install on Windows

For Windows 11 on x64. The driver uses the IPP driver of Windows, so there is no driver file to sign.

1. Pair the printer in **Settings > Bluetooth & devices** (see the main `README.md`).
2. Download `niimbot-d101-driver-windows-x64.zip` from the [latest release](https://github.com/pepsi133/niimbot-d101-for-pc/releases/latest),
   and extract it.
3. Open PowerShell with "Run as administrator", go to the extracted folder, and run
   `powershell -ExecutionPolicy Bypass -File .\install.ps1`

Every program now shows the printer *NIIMBOT D101*. Choose the label size as the paper size. The driver starts when you log
in, and runs without administrator rights. To remove it, run `uninstall.ps1` from `C:\Program Files\niimbot-d101` as
administrator.

The program is not signed, so Windows can warn about it. It also works with Windows protected print mode, if you run the
installer while you are logged in at the computer.

To build it yourself, you need Visual Studio 2022 or its Build Tools, with "Desktop development with C++", and Git. Run
`powershell -ExecutionPolicy Bypass -File driver\windows\build.ps1`. The result is in `driver\windows\out`. The script also builds
current versions of zlib, libpng and libjpeg-turbo, and takes about 4 minutes.

## Use

- The web page http://localhost:8101/ has the settings of each printer. *Printing Defaults* holds the density (1-3),
  the dithering, the label kind and the print offset. *Media* holds the loaded label size. *Calibrate Labels* lets the
  printer learn the label gaps.
- Landscape sizes such as 50x25mm are in reading direction. The driver turns them for the print head.
- The driver connects for each job and releases the printer afterwards. If the printer is off, the job waits.
  If the cover is open, the job also waits.
- You can delete a job that waits in the print queue of the system, or on the web page. This can take some seconds.
  After a restart of Windows, you see the waiting jobs only on the web page.

![Web page with the printing defaults](../docs/images/driver-defaults.png)

## Known limits

- The print mode *Color* gives the same grey print as *Monochrome*. The driver offers it only because CUPS on Ubuntu 24.04
  sends color in any case.
- The driver does not correct the length scale of a roll (`docs/MEASURING.md`). On cable labels, the print is about 2 % too
  long.
- Print dialogs do not show the density, dithering and offset options. Set them on the web page, or send them with
  `niimbot-d101-app submit -o label-density=3 FILE`.
- For copies with `submit`, use `-o copies=N`. PAPPL 1.3.1 ignores `-n N`.
- `lp -n N file.png` prints one label, because CUPS passes a PNG or JPEG file on without the count.
  Documents from programs are not affected.
- Small text in a picture gets blurry if the driver scales it. Make the picture as large as the label (399x200 dots for
  50x25mm), save it with a resolution of 203 dpi, and use `-o print-scaling=none`.

## Test

`tests/test_driver.py` compares the C code with the Python package. `make niimbot-d101-app-test` builds a version that
also accepts `d101://test:PORT`, where `tests/fake_printer.py PORT FOLDER` plays the printer. `tests/test_driver_e2e.py` uses it
to print through the whole driver. With `D101_TEST_CUPS=1`, it also adds a CUPS queue for a moment, and needs `sudo`.
