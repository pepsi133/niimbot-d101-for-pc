// Printer application for the NIIMBOT D101: an IPP printer on localhost, built on PAPPL.

#include "d101.h"

#ifdef _WIN32
#  include <winsock2.h>
#  include <windows.h>
#endif
#include <pappl/pappl.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#  define sleep(seconds) Sleep(1000 * (seconds))
#else
#  include <fcntl.h>
#  include <spawn.h>
#  include <sys/wait.h>
#  include <unistd.h>
extern char **environ;
#  ifdef D101_TEST_TRANSPORT
#    include <arpa/inet.h>
#    include <netinet/in.h>
#  endif
#endif

#define VERSION "0.1.2"
#define DEFAULT_PORT 8101
#define SCHEME "d101"
#ifdef D101_TEST_TRANSPORT
#  define PROGRAM "niimbot-d101-app-test"
#else
#  define PROGRAM "niimbot-d101-app"
#endif

// Common label sizes, in both directions. Any other size works as a custom size.
static const char * const media[] =
{
  "om_50x25mm_50x25mm", "om_25x50mm_25x50mm",
  "om_30x25mm_30x25mm", "om_25x30mm_25x30mm",
  "om_40x20mm_40x20mm", "om_20x40mm_20x40mm",
  "om_30x20mm_30x20mm", "om_20x30mm_20x30mm",
  "om_50x15mm_50x15mm", "om_15x50mm_15x50mm",
  "om_30x15mm_30x15mm", "om_15x30mm_15x30mm",
  "om_40x14mm_40x14mm", "om_14x40mm_14x40mm",
  "om_30x14mm_30x14mm", "om_14x30mm_14x30mm",
  "om_40x12mm_40x12mm", "om_12x40mm_12x40mm",
  "om_30x12mm_30x12mm", "om_12x30mm_12x30mm",
  "om_22x12mm_22x12mm", "om_12x22mm_12x22mm",
  "custom_min_10x10mm", "custom_max_200x200mm"
};

static pappl_pr_driver_t drivers[] =
{
  { "niimbot_d101", "NIIMBOT D101", "MFG:NIIMBOT;MDL:D101;CMD:D101;", NULL }
};

static const char * const strings =
  "\"label-density\" = \"Density (1-3)\";\n"
  "\"label-dither\" = \"Image dithering\";\n"
  "\"label-dither.atkinson\" = \"Atkinson (clean text)\";\n"
  "\"label-dither.floyd-steinberg\" = \"Floyd-Steinberg (smooth greys)\";\n"
  "\"label-dither.threshold\" = \"None (black and white only)\";\n"
  "\"label-kind\" = \"Label kind\";\n"
  "\"label-kind.auto\" = \"Read from the roll\";\n"
  "\"label-kind.gap\" = \"Paper with gaps\";\n"
  "\"label-kind.transparent\" = \"Transparent\";\n"
  "\"label-offset-x\" = \"Move print right (1/100 mm)\";\n"
  "\"label-offset-y\" = \"Move print down (1/100 mm)\";\n";

typedef struct
{
  uint8_t	*grey;		// Page in 8-bit grey
  unsigned	width, height;
  uint8_t	*rows;		// Finished page that waits for identical ones
  d101_job_t	print;		// Settings and copy count for that page
} job_data_t;


//
// Device
//

static bool
device_open(pappl_device_t *device, const char *uri, const char *name)
{
  const char	*address = strstr(uri, "://");
  d101_t	*d = calloc(1, sizeof(d101_t));
  bool		ok;

  (void)name;
  if (!address || !d)
  {
    free(d);
    return (false);
  }
  address += 3;

#ifdef D101_TEST_TRANSPORT
  if (!strncmp(address, "test:", 5))
  {
    struct sockaddr_in	peer = { .sin_family = AF_INET, .sin_port = htons((uint16_t)atoi(address + 5)),
				 .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    int			fd = (int)socket(AF_INET, SOCK_STREAM, 0);

    d101_attach(d, fd);
    ok = !connect(fd, (struct sockaddr *)&peer, sizeof(peer));
  }
  else
#endif
  ok = d101_connect(d, address);

  if (!ok || !d101_handshake(d))
  {
    papplDeviceError(device, "%s", d->message);
    d101_close(d);
    free(d);
    return (false);
  }
  papplDeviceSetData(device, d);
  return (true);
}


#ifdef _WIN32
// Windows ends the link a moment later. A new connection within 0.5 s breaks together with the old
// link.
static void
release_link(const d101_t *d)
{
  if (d->address[0])
    Sleep(1000);
}

#else
// BlueZ can keep the link up after the socket closes, which locks out the phone and other hosts.
static void
release_link(const d101_t *d)
{
  char		*args[] = { "timeout", "5", "bluetoothctl", "disconnect", (char *)d->address, NULL };
  pid_t		pid;
  posix_spawn_file_actions_t quiet;

  if (!d->address[0])
    return;
  posix_spawn_file_actions_init(&quiet);
  posix_spawn_file_actions_addopen(&quiet, 0, "/dev/null", O_RDONLY, 0);
  posix_spawn_file_actions_addopen(&quiet, 1, "/dev/null", O_WRONLY, 0);
  posix_spawn_file_actions_addopen(&quiet, 2, "/dev/null", O_WRONLY, 0);
  if (!posix_spawnp(&pid, args[0], &quiet, NULL, args, environ))
    waitpid(pid, NULL, 0);
  posix_spawn_file_actions_destroy(&quiet);
}
#endif


static void
device_close(pappl_device_t *device)
{
  d101_t *d = papplDeviceGetData(device);

  if (d)
  {
    d101_close(d);
    release_link(d);
  }
  free(d);
  papplDeviceSetData(device, NULL);
}


// The driver talks to the d101_t directly, because every step needs a reply.
static ssize_t
device_read(pappl_device_t *device, void *buffer, size_t bytes)
{
  (void)device; (void)buffer; (void)bytes;
  return (-1);
}


static ssize_t
device_write(pappl_device_t *device, const void *buffer, size_t bytes)
{
  (void)device; (void)buffer; (void)bytes;
  return (-1);
}


static pappl_preason_t
device_status(pappl_device_t *device)
{
  (void)device;
  return (PAPPL_PREASON_NONE);
}


static char *
device_id(pappl_device_t *device, char *buffer, size_t bufsize)
{
  (void)device;
  papplCopyString(buffer, drivers[0].device_id, bufsize);
  return (buffer);
}


// Report one paired device, if it is a D101. The address has no colons, because PAPPL refuses them in
// the host part of a device URI.
static bool
report_device(const char *address, const char *name, pappl_device_cb_t cb, void *data)
{
  char	uri[64], info[160];

  if (strncmp(name, "D101", 4) || strlen(address) != 12)
    return (false);
  snprintf(uri, sizeof(uri), SCHEME "://%s", address);
  snprintf(info, sizeof(info), "NIIMBOT %s (Bluetooth)", name);
  return (cb(info, uri, drivers[0].device_id, data));
}


// List the paired printers.
#ifdef _WIN32
static bool
device_list(pappl_device_cb_t cb, void *data, pappl_deverror_cb_t err_cb, void *err_data)
{
  char	address[64], name[128];
  bool	found = false;
  HKEY	devices;

  (void)err_cb; (void)err_data;
  if (RegOpenKeyExA(HKEY_LOCAL_MACHINE,
                    "SYSTEM\\CurrentControlSet\\Services\\BTHPORT\\Parameters\\Devices", 0, KEY_READ,
                    &devices))
    return (false);			// No Bluetooth device was ever paired
  for (DWORD i = 0; !found; i ++)
  {
    DWORD size = sizeof(address);

    if (RegEnumKeyExA(devices, i, address, &size, NULL, NULL, NULL, NULL))
      break;
    size = sizeof(name) - 1;
    memset(name, 0, sizeof(name));
    if (RegGetValueA(devices, address, "Name", RRF_RT_REG_BINARY, NULL, name, &size))
      continue;
    _strupr_s(address, sizeof(address));
    found = report_device(address, name, cb, data);
  }
  RegCloseKey(devices);
  return (found);
}

#else
static bool
device_list(pappl_device_cb_t cb, void *data, pappl_deverror_cb_t err_cb, void *err_data)
{
  char	line[256], b[6][3], address[13], name[128];
  bool	found = false;
  // Without a running Bluetooth service, bluetoothctl waits forever.
  FILE	*fp = popen("timeout 5 bluetoothctl devices Paired 2>/dev/null </dev/null", "r");

  if (!fp)
  {
    if (err_cb)
      err_cb("Unable to run bluetoothctl.", err_data);
    return (false);
  }
  while (!found && fgets(line, sizeof(line), fp))
  {
    if (sscanf(line, "Device %2s:%2s:%2s:%2s:%2s:%2s %127[^\n]", b[0], b[1], b[2], b[3], b[4], b[5],
               name) != 7)
      continue;
    snprintf(address, sizeof(address), "%s%s%s%s%s%s", b[0], b[1], b[2], b[3], b[4], b[5]);
    found = report_device(address, name, cb, data);
  }
  pclose(fp);
  return (found);
}
#endif


//
// Job options
//

// Value from the job, else the printer default.
static void
vendor_option(pappl_job_t *job, pappl_pr_options_t *options, const char *name, char *value,
              size_t size)
{
  const char	*set = cupsGetOption(name, options->num_vendor, options->vendor);
  char		attribute[64];
  ipp_t		*attrs;

  *value = '\0';
  if (set)
  {
    papplCopyString(value, set, size);
    return;
  }
  attrs = papplPrinterGetDriverAttributes(papplJobGetPrinter(job));
  snprintf(attribute, sizeof(attribute), "%s-default", name);
  ipp_attribute_t *found = ippFindAttribute(attrs, attribute, IPP_TAG_ZERO);
  if (found)
    ippAttributeString(found, value, size);
  ippDelete(attrs);
}


static int
offset_dots(pappl_job_t *job, pappl_pr_options_t *options, const char *name)
{
  char	value[32];
  int	hundredths;

  vendor_option(job, options, name, value, sizeof(value));
  hundredths = atoi(value) * 8;
  return ((hundredths + (hundredths < 0 ? -50 : 50)) / 100);
}


static d101_label_t
label_kind(d101_t *d, const char *kind)
{
  int type = 0;

  if (!strcmp(kind, "gap"))
    return (D101_GAP);
  if (!strcmp(kind, "transparent"))
    return (D101_TRANSPARENT);
  d101_label_type(d, &type);
  return (type == D101_TRANSPARENT ? D101_TRANSPARENT : D101_GAP);
}


//
// Raster callbacks
//

static bool
job_canceled(void *data)
{
  return (papplJobIsCanceled((pappl_job_t *)data));
}


static bool
start_job(pappl_job_t *job, pappl_pr_options_t *options, pappl_device_t *device)
{
  (void)options; (void)device;
  papplJobSetData(job, calloc(1, sizeof(job_data_t)));
  return (papplJobGetData(job) != NULL);
}


static bool
start_page(pappl_job_t *job, pappl_pr_options_t *options, pappl_device_t *device, unsigned page)
{
  job_data_t *data = papplJobGetData(job);

  (void)device; (void)page;
  if ((options->header.cupsBitsPerPixel != 8 && options->header.cupsBitsPerPixel != 24) ||
      options->header.cupsWidth > 1650 ||
      options->header.cupsHeight > 1650)
  {
    papplJobSetMessage(job, "Unsupported page: %ux%u, %u bits.", options->header.cupsWidth,
                       options->header.cupsHeight, options->header.cupsBitsPerPixel);
    return (false);
  }
  data->width  = options->header.cupsWidth;
  data->height = options->header.cupsHeight;
  free(data->grey);
  if ((data->grey = malloc((size_t)data->width * data->height)) == NULL)
    return (false);
  memset(data->grey, 255, (size_t)data->width * data->height);
  return (true);
}


static bool
write_line(pappl_job_t *job, pappl_pr_options_t *options, pappl_device_t *device, unsigned y,
           const unsigned char *line)
{
  job_data_t *data = papplJobGetData(job);

  (void)device;
  if (y >= data->height)
    return (true);
  uint8_t *row = data->grey + (size_t)y * data->width;
  if (options->header.cupsBitsPerPixel == 24)
  {
    for (unsigned x = 0; x < data->width; x ++, line += 3)
      row[x] = (uint8_t)((line[0] * 299 + line[1] * 587 + line[2] * 114 + 500) / 1000);
    return (true);
  }
  memcpy(row, line, data->width);
  if (options->header.cupsColorSpace == CUPS_CSPACE_K)	// 255 is black here
  {
    for (unsigned x = 0; x < data->width; x ++)
      row[x] = (uint8_t)(255 - row[x]);
  }
  return (true);
}


// Print the waiting page. An open cover or a missing roll pauses the job.
static bool
print_waiting(pappl_job_t *job, pappl_pr_options_t *options, pappl_device_t *device)
{
  job_data_t		*data = papplJobGetData(job);
  d101_t		*d = papplDeviceGetData(device);
  pappl_printer_t	*printer = papplJobGetPrinter(job);
  char			kind[64];
  bool			ok;

  if (!data->rows)
    return (true);
  vendor_option(job, options, "label-kind", kind, sizeof(kind));

  for (;;)
  {
    pappl_preason_t reason;

    data->print.label = label_kind(d, kind);
    if ((ok = d101_print(d, &data->print)))
      break;
    if (d->error == D101_ERR_COVER)
      reason = PAPPL_PREASON_COVER_OPEN;
    else if (d->error == D101_ERR_PAPER)
      reason = PAPPL_PREASON_MEDIA_EMPTY;
    else
      break;

    papplJobSetMessage(job, "%s", d->message);
    papplPrinterSetReasons(printer, reason, PAPPL_PREASON_DEVICE_STATUS);
    for (int i = 0; i < 3 && !papplJobIsCanceled(job); i ++)
      sleep(1);
    if (papplJobIsCanceled(job))
      break;
  }
  papplPrinterSetReasons(printer, PAPPL_PREASON_NONE, PAPPL_PREASON_DEVICE_STATUS);
  free(data->rows);
  data->rows = NULL;

  if (!ok && d->error != D101_ERR_CANCELED && !papplJobIsCanceled(job))
  {
    papplJobSetMessage(job, "%s", d->message);
    papplLogJob(job, PAPPL_LOGLEVEL_ERROR, "%s", d->message);
    return (false);
  }
  return (true);
}


static bool
end_page(pappl_job_t *job, pappl_pr_options_t *options, pappl_device_t *device, unsigned page)
{
  job_data_t	*data = papplJobGetData(job);
  const char	*format = papplJobGetFormat(job);
  char		value[64];
  d101_dither_t	dither = D101_ATKINSON;
  uint8_t	*rows;
  unsigned	height, copies = 1;

  (void)page;
  if (papplJobIsCanceled(job))
    return (true);

  vendor_option(job, options, "label-dither", value, sizeof(value));
  if (!strcmp(value, "threshold") || options->print_color_mode == PAPPL_COLOR_MODE_BI_LEVEL)
    dither = D101_THRESHOLD;
  else if (!strcmp(value, "floyd-steinberg"))
    dither = D101_FLOYD_STEINBERG;
  d101_dither(data->grey, data->width, data->height, dither);
  rows = d101_page(data->grey, data->width, data->height,
                   offset_dots(job, options, "label-offset-x"),
                   offset_dots(job, options, "label-offset-y"), &height);
  if (!rows)
    return (false);

  // PAPPL repeats the page of an image file for each copy. Raster jobs carry a count.
  if (strcmp(format, "image/png") && strcmp(format, "image/jpeg") && options->copies > 1)
    copies = (unsigned)options->copies;

  // CUPS and Windows also repeat pages. Identical pages become one print with a copy count,
  // because the printer makes copies faster than separate prints.
  if (data->rows && data->print.height == height &&
      !memcmp(data->rows, rows, (size_t)height * D101_ROW_BYTES))
  {
    data->print.copies += copies;
    free(rows);
    return (true);
  }
  if (!print_waiting(job, options, device))
  {
    free(rows);
    return (false);
  }

  vendor_option(job, options, "label-density", value, sizeof(value));
  data->rows  = rows;
  data->print = (d101_job_t){ .rows = rows, .height = height, .copies = copies,
                              .density = atoi(value), .canceled = job_canceled, .data = job };
  if (data->print.density < 1 || data->print.density > 3)
    data->print.density = 2;
  return (true);
}


static bool
end_job(pappl_job_t *job, pappl_pr_options_t *options, pappl_device_t *device)
{
  job_data_t	*data = papplJobGetData(job);
  bool		ok = true;

  if (data)
  {
    if (!papplJobIsCanceled(job))
      ok = print_waiting(job, options, device);
    free(data->rows);
    free(data->grey);
  }
  free(data);
  papplJobSetData(job, NULL);
  return (ok);
}


// Do not connect only to read a status: the printer serves one host at a time.
static bool
update_status(pappl_printer_t *printer)
{
  (void)printer;
  return (true);
}


//
// Calibration page
//

static bool
calibrate_page(pappl_client_t *client, void *data)
{
  pappl_printer_t	*printer = data;
  const char		*status = NULL;
  char			path[256], message[128];

  if (!papplClientHTMLAuthorize(client))
    return (true);

  if (papplClientGetMethod(client) == HTTP_STATE_POST)
  {
    cups_option_t	*form = NULL;
    int			num_form = papplClientGetForm(client, &form);
    const char		*kind = cupsGetOption("kind", num_form, form);
    pappl_device_t	*device;

    if (!papplClientIsValidForm(client, num_form, form))
      status = "Invalid form submission.";
    else if ((device = papplPrinterOpenDevice(printer)) == NULL)
      status = "The printer is busy or does not answer. Make sure that it is on, and try again.";
    else
    {
      d101_t *d = papplDeviceGetData(device);

      if (d101_calibrate(d, label_kind(d, kind ? kind : "auto")))
        status = "Calibration done.";
      else
      {
        papplCopyString(message, d->message, sizeof(message));
        status = message;
      }
      papplPrinterCloseDevice(printer);
    }
    cupsFreeOptions(num_form, form);
  }

  papplClientHTMLPrinterHeader(client, printer, "Calibrate Labels", 0, NULL, NULL);
  if (status)
  {
    papplClientHTMLPuts(client, "<div class=\"banner\">");
    papplClientHTMLEscape(client, status, 0);
    papplClientHTMLPuts(client, "</div>\n");
  }
  papplClientHTMLPuts(client, "<p>The printer learns where the labels start. "
                              "It feeds two to three blank labels.</p>\n");
  papplClientHTMLStartForm(client, papplPrinterGetPath(printer, "calibrate", path, sizeof(path)),
                           false);
  papplClientHTMLPuts(client,
      "<select name=\"kind\"><option value=\"auto\">Read the label kind from the roll</option>"
      "<option value=\"gap\">Paper with gaps</option>"
      "<option value=\"transparent\">Transparent</option></select> "
      "<input type=\"submit\" value=\"Calibrate\"></form>\n");
  papplClientHTMLPrinterFooter(client);
  return (true);
}


static void
printer_created(pappl_printer_t *printer, void *data)
{
  char path[256];

  (void)data;
  papplPrinterGetPath(printer, "calibrate", path, sizeof(path));
  papplSystemAddResourceCallback(papplPrinterGetSystem(printer), path, "text/html", calibrate_page,
                                 printer);
  papplPrinterAddLink(printer, "Calibrate Labels", path,
                      PAPPL_LOPTIONS_NAVIGATION | PAPPL_LOPTIONS_STATUS);
}


static void
printer_deleted(pappl_printer_t *printer, pappl_pr_driver_data_t *data)
{
  char path[256];

  (void)data;
  papplPrinterGetPath(printer, "calibrate", path, sizeof(path));
  papplSystemRemoveResource(papplPrinterGetSystem(printer), path);
}


//
// Driver and system
//

static bool
driver_setup(pappl_system_t *system, const char *driver_name, const char *device_uri,
             const char *device_id_string, pappl_pr_driver_data_t *data, ipp_t **attrs, void *cb_data)
{
  static const int		densities[] = { 1, 2, 3 };
  static const char * const	dithers[] = { "atkinson", "floyd-steinberg", "threshold" };
  static const char * const	kinds[] = { "auto", "gap", "transparent" };

  (void)system; (void)device_uri; (void)device_id_string; (void)cb_data;
  if (strcmp(driver_name, drivers[0].name))
    return (false);

  papplCopyString(data->make_and_model, drivers[0].description, sizeof(data->make_and_model));
  data->delete_cb     = printer_deleted;
  data->rstartjob_cb  = start_job;
  data->rstartpage_cb = start_page;
  data->rwriteline_cb = write_line;
  data->rendpage_cb   = end_page;
  data->rendjob_cb    = end_job;
  data->status_cb     = update_status;

  data->kind            = PAPPL_KIND_LABEL | PAPPL_KIND_ROLL;
  data->ppm             = 40;
  // Accept color and turn it into grey: libcupsfilters 2.0.0 (Ubuntu 24.04) always sends color.
  data->color_supported = PAPPL_COLOR_MODE_MONOCHROME | PAPPL_COLOR_MODE_BI_LEVEL | PAPPL_COLOR_MODE_COLOR;
  data->color_default   = PAPPL_COLOR_MODE_MONOCHROME;
  data->content_default = PAPPL_CONTENT_AUTO;
  data->quality_default = IPP_QUALITY_NORMAL;
  data->scaling_default = PAPPL_SCALING_AUTO;
  data->raster_types    = PAPPL_PWG_RASTER_TYPE_SGRAY_8 | PAPPL_PWG_RASTER_TYPE_BLACK_8 |
                          PAPPL_PWG_RASTER_TYPE_SRGB_8;
  data->duplex          = PAPPL_DUPLEX_NONE;
  data->sides_supported = data->sides_default = PAPPL_SIDES_ONE_SIDED;
  data->num_resolution  = 1;
  data->x_resolution[0] = data->y_resolution[0] = data->x_default = data->y_default = 203;
  data->left_right      = data->bottom_top = 50;	// The head reaches 24 of 25 mm

  data->num_media = (int)(sizeof(media) / sizeof(media[0]));
  memcpy((void *)data->media, media, sizeof(media));
  data->num_source = 1;
  data->source[0]  = "main-roll";
  data->num_type   = 1;
  data->type[0]    = "labels";
  papplCopyString(data->media_ready[0].size_name, media[0], sizeof(data->media_ready[0].size_name));
  data->media_ready[0].size_width    = 5000;
  data->media_ready[0].size_length   = 2500;
  data->media_ready[0].left_margin   = data->media_ready[0].right_margin = data->left_right;
  data->media_ready[0].bottom_margin = data->media_ready[0].top_margin = data->bottom_top;
  data->media_ready[0].tracking      = PAPPL_MEDIA_TRACKING_GAP;
  papplCopyString(data->media_ready[0].source, "main-roll", sizeof(data->media_ready[0].source));
  papplCopyString(data->media_ready[0].type, "labels", sizeof(data->media_ready[0].type));
  data->media_default      = data->media_ready[0];
  data->tracking_supported = PAPPL_MEDIA_TRACKING_GAP;
  data->mode_configured    = data->mode_supported = PAPPL_LABEL_MODE_TEAR_OFF;

  *attrs = ippNew();
  data->vendor[data->num_vendor ++] = "label-density";
  ippAddIntegers(*attrs, IPP_TAG_PRINTER, IPP_TAG_INTEGER, "label-density-supported", 3, densities);
  ippAddInteger(*attrs, IPP_TAG_PRINTER, IPP_TAG_INTEGER, "label-density-default", 2);
  data->vendor[data->num_vendor ++] = "label-dither";
  ippAddStrings(*attrs, IPP_TAG_PRINTER, IPP_TAG_KEYWORD, "label-dither-supported", 3, NULL, dithers);
  ippAddString(*attrs, IPP_TAG_PRINTER, IPP_TAG_KEYWORD, "label-dither-default", NULL, dithers[0]);
  data->vendor[data->num_vendor ++] = "label-kind";
  ippAddStrings(*attrs, IPP_TAG_PRINTER, IPP_TAG_KEYWORD, "label-kind-supported", 3, NULL, kinds);
  ippAddString(*attrs, IPP_TAG_PRINTER, IPP_TAG_KEYWORD, "label-kind-default", NULL, kinds[0]);
  data->vendor[data->num_vendor ++] = "label-offset-x";
  ippAddRange(*attrs, IPP_TAG_PRINTER, "label-offset-x-supported", -1000, 1000);
  ippAddInteger(*attrs, IPP_TAG_PRINTER, IPP_TAG_INTEGER, "label-offset-x-default", 0);
  data->vendor[data->num_vendor ++] = "label-offset-y";
  ippAddRange(*attrs, IPP_TAG_PRINTER, "label-offset-y-supported", -1000, 1000);
  ippAddInteger(*attrs, IPP_TAG_PRINTER, IPP_TAG_INTEGER, "label-offset-y-default", 0);
  return (true);
}


static pappl_system_t *
system_setup(int num_options, cups_option_t *options, void *data)
{
  const char	*port = cupsGetOption("server-port", num_options, options);
  const char	*level = cupsGetOption("log-level", num_options, options);
  pappl_loglevel_t loglevel = PAPPL_LOGLEVEL_INFO;
  pappl_system_t *system;

  (void)data;
  if (level && !strcmp(level, "debug"))
    loglevel = PAPPL_LOGLEVEL_DEBUG;
  else if (level && !strcmp(level, "warn"))
    loglevel = PAPPL_LOGLEVEL_WARN;

  system = papplSystemCreate(PAPPL_SOPTIONS_MULTI_QUEUE | PAPPL_SOPTIONS_WEB_INTERFACE,
                             "NIIMBOT D101", port ? atoi(port) : DEFAULT_PORT, NULL,
                             cupsGetOption("spool-directory", num_options, options),
                             cupsGetOption("log-file", num_options, options), loglevel, NULL, false);
  if (!system)
    return (NULL);
  papplSystemAddListeners(system, "localhost");
  papplSystemAddStringsData(system, "/en.strings", "en", strings);
  papplSystemSetPrinterDrivers(system, 1, drivers, NULL, printer_created, driver_setup, NULL);
  return (system);
}


#ifdef _WIN32
// PAPPL names its settings and its registry key after argv[0], and keeps the backslash and ".exe" of
// a full path. Give it a plain name, and let it find this program through PATH.
static void
fix_program_name(char *argv[])
{
  static char	name[] = PROGRAM;
  char		folder[MAX_PATH], path[8192], *end;
  DWORD		length = GetEnvironmentVariableA("PATH", path, sizeof(path));

  GetModuleFileNameA(NULL, folder, sizeof(folder));
  if ((end = strrchr(folder, '\\')) != NULL && length < sizeof(path))
  {
    char longer[sizeof(folder) + sizeof(path) + 8];

    *end = '\0';
    snprintf(longer, sizeof(longer), "PATH=%s;%s", folder, length ? path : "");
    _putenv(longer);
  }
  argv[0] = name;
}
#endif


int
main(int argc, char *argv[])
{
#ifdef _WIN32
  fix_program_name(argv);
#endif
#ifdef D101_SERVICE
  // The program without a console window: only the server, so that it needs no arguments.
  char *server[] = { argv[0], "server", NULL };
  if (argc == 1)
  {
    argc = 2;
    argv = server;
  }
#endif
  papplDeviceAddScheme(SCHEME, PAPPL_DEVTYPE_CUSTOM_LOCAL, device_list, device_open, device_close,
                       device_read, device_write, device_status, device_id);
  // PAPPL 1.3.1 crashes on its web pages if there is no footer.
  return (papplMainloop(argc, argv, VERSION, "NIIMBOT D101 printer application " VERSION, 1, drivers, NULL, driver_setup, NULL, NULL,
                        system_setup, NULL, NULL));
}
