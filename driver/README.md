# Linux driver: niimbot-d101-app

A printer application (an IPP printer on localhost) built on [PAPPL](https://github.com/michaelrsweet/pappl).
CUPS sees a normal driverless printer, so any program can print.

## Install

On Debian 13, Ubuntu 24.04 or Ubuntu 26.04, in the folder of this repository:

```
sudo apt install gcc make pkg-config libpappl-dev libcups2-dev cups bluez
make -C driver
sudo make -C driver install
systemctl --user daemon-reload
systemctl --user enable --now niimbot-d101-app
```

The driver runs as your user, starts when you log in, and listens only on localhost. To let it run without a login, use
`sudo loginctl enable-linger $USER`.

Pair the printer (see the main `README.md`). Then add it. `devices` prints the address to use, without colons. It can also
list other printers in your network. Use the line that starts with `d101://`:

```
niimbot-d101-app devices
niimbot-d101-app add -d label -v d101://001122334455 -m niimbot_d101
sudo lpadmin -p label -E -v ipp://localhost:8101/ipp/print/label -m everywhere
lp -d label -o media=om_50x25mm_50x25mm document.pdf
```

Programs now show a printer with the name *label*. Choose the label size as the paper size.

To remove it: `sudo lpadmin -x label`, `systemctl --user disable --now niimbot-d101-app` and
`sudo make -C driver uninstall`.

## Use

- The web page http://localhost:8101/ has the settings of each printer. *Printing Defaults* holds the density (1-3),
  the dithering, the label kind and the print offset. *Media* holds the loaded label size. *Calibrate Labels* lets the
  printer learn the label gaps.
- Landscape sizes such as 50x25mm are in reading direction. The driver turns them for the print head.
- The driver connects for each job and releases the printer afterwards. If the printer is off, the job waits.
  If the cover is open, the job also waits.

![Web page with the printing defaults](../docs/images/driver-defaults.png)

## Known limits

- The print mode *Color* gives the same grey print as *Monochrome*. The driver offers it only because CUPS on Ubuntu 24.04
  sends color in any case.
- The driver does not correct the length scale of a roll (`docs/MEASURING.md`). On cable labels, the print is about 2 % too
  long.
- CUPS print dialogs do not show the density, dithering and offset options. Set them on the web page, or send them with
  `niimbot-d101-app submit -o label-density=3 FILE`.
- For copies with `submit`, use `-o copies=N`. PAPPL 1.3.1 ignores `-n N`.
- `lp -n N file.png` prints one label, because CUPS passes a PNG or JPEG file on without the count.
  Documents from programs are not affected.

## Test

`tests/test_driver.py` compares the C code with the Python package. `make niimbot-d101-app-test` builds a version that
also accepts `d101://test:PORT`, where `tests/fake_printer.py PORT FOLDER` plays the printer. `tests/test_driver_e2e.py` uses it
to print through the whole driver. With `D101_TEST_CUPS=1`, it also adds a CUPS queue for a moment, and needs `sudo`.
