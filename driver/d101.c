// NIIMBOT D101 protocol, row encoder and page renderer (docs/PROTOCOL.md).

#include "d101.h"

#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RFCOMM_CHANNEL 1
#define CONNECT_ATTEMPTS 3

#ifdef _WIN32
#  include <winsock2.h>
#  include <ws2bth.h>
#  include <windows.h>
#  include <intrin.h>

#  define __builtin_popcount __popcnt
#  define MSG_NOSIGNAL 0
#  define poll WSAPoll
#  define close closesocket
#  define net_error() WSAGetLastError()
#  define NET_INTR WSAEINTR
#  define NET_RETRY(e) ((e) == WSAEHOSTDOWN || (e) == WSAEHOSTUNREACH || (e) == WSAECONNREFUSED)
#  define NET_UNPAIRED(e) ((e) == WSAEACCES)
#  define NET_ABSENT(e) ((e) == WSAENETDOWN || (e) == WSAEAFNOSUPPORT)
#else
#  include <poll.h>
#  include <sys/socket.h>
#  include <sys/time.h>
#  include <time.h>
#  include <unistd.h>

#  define net_error() errno
#  define NET_INTR EINTR
#  define NET_RETRY(e) ((e) == EHOSTDOWN || (e) == EHOSTUNREACH || (e) == EBUSY || (e) == ECONNREFUSED)
#  define NET_UNPAIRED(e) ((e) == EACCES || (e) == EPERM || (e) == ELOOP)
#  define NET_ABSENT(e) ((e) == ENETDOWN || (e) == EAFNOSUPPORT)

// From the BlueZ headers, so that the build does not need them.
#  define BTPROTO_RFCOMM_ 3
struct sockaddr_rc_
{
  sa_family_t	family;
  uint8_t	address[6];
  uint8_t	channel;
};
#endif


static bool
fail(d101_t *d, d101_error_t error, const char *format, ...)
{
  va_list ap;

  va_start(ap, format);
  vsnprintf(d->message, sizeof(d->message), format, ap);
  va_end(ap);
  d->error = error;
  return (false);
}


#ifdef _WIN32
static int64_t
now_ms(void)
{
  return ((int64_t)GetTickCount64());
}


static void
sleep_ms(long ms)
{
  Sleep((DWORD)ms);
}


static const char *
net_message(int error, char *buffer, size_t size)
{
  snprintf(buffer, size, "Windows error %d", error);
  return (buffer);
}


// Returns 0 or an error code.
static int
link_open(d101_t *d, const unsigned b[6])
{
  SOCKADDR_BTH	peer = { .addressFamily = AF_BTH, .port = RFCOMM_CHANNEL };
  WSADATA	wsa;
  SOCKET	s;

  for (int i = 0; i < 6; i ++)
    peer.btAddr = (peer.btAddr << 8) | b[i];
  WSAStartup(MAKEWORD(2, 2), &wsa);
  if ((s = socket(AF_BTH, SOCK_STREAM, BTHPROTO_RFCOMM)) == INVALID_SOCKET)
    return (net_error());
  d->fd = (int)s;			// Windows keeps socket handles within 32 bits
  return (connect(s, (struct sockaddr *)&peer, sizeof(peer)) ? net_error() : 0);
}

#else
static int64_t
now_ms(void)
{
  struct timespec t;

  clock_gettime(CLOCK_MONOTONIC, &t);
  return (t.tv_sec * (int64_t)1000 + t.tv_nsec / 1000000);
}


static void
sleep_ms(long ms)
{
  struct timespec t = { ms / 1000, (ms % 1000) * 1000000L };

  nanosleep(&t, NULL);
}


static const char *
net_message(int error, char *buffer, size_t size)
{
  snprintf(buffer, size, "%s", strerror(error));
  return (buffer);
}


// Returns 0 or an error code.
static int
link_open(d101_t *d, const unsigned b[6])
{
  struct sockaddr_rc_	peer = { .family = AF_BLUETOOTH, .channel = RFCOMM_CHANNEL };
  struct timeval	timeout = { 15, 0 };

  for (int i = 0; i < 6; i ++)
    peer.address[i] = (uint8_t)b[5 - i];	// Least significant byte first
  if ((d->fd = socket(AF_BLUETOOTH, SOCK_STREAM | SOCK_CLOEXEC, BTPROTO_RFCOMM_)) < 0)
    return (net_error());
  setsockopt(d->fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
  return (connect(d->fd, (struct sockaddr *)&peer, sizeof(peer)) ? net_error() : 0);
}
#endif


//
// Connection
//

void
d101_attach(d101_t *d, int fd)
{
  memset(d, 0, sizeof(*d));
  d->fd             = fd;
  d->buffer_packets = 1700;
  d->block_rows     = D101_BLOCK_ROWS;
}


bool
d101_connect(d101_t *d, const char *address)
{
  char		text[96];
  unsigned	b[6];

  d101_attach(d, -1);
  if (sscanf(address, "%2x:%2x:%2x:%2x:%2x:%2x", b, b + 1, b + 2, b + 3, b + 4, b + 5) != 6 &&
      sscanf(address, "%2x%2x%2x%2x%2x%2x", b, b + 1, b + 2, b + 3, b + 4, b + 5) != 6)
    return (fail(d, D101_ERR_CONNECT, "Bad Bluetooth address."));
  snprintf(d->address, sizeof(d->address), "%02X:%02X:%02X:%02X:%02X:%02X", b[0], b[1], b[2], b[3],
           b[4], b[5]);

  for (int attempt = 1; ; attempt ++)
  {
    int error = link_open(d, b);

    if (!error)
      return (true);
    d101_close(d);
    if (NET_ABSENT(error))
      return (fail(d, D101_ERR_CONNECT, "This computer has no Bluetooth, or it is switched off."));

    // A printer that is on can miss the first call.
    if (attempt < CONNECT_ATTEMPTS && NET_RETRY(error))
    {
      sleep_ms(1000);
      continue;
    }
    if (NET_UNPAIRED(error))
      return (fail(d, D101_ERR_PAIRING, "The printer is not paired, or the pairing is stale."));
    return (fail(d, D101_ERR_CONNECT, "The printer does not answer (%s). Make sure that it is on.",
                 net_message(error, text, sizeof(text))));
  }
}


void
d101_close(d101_t *d)
{
  if (d->fd >= 0)
    close(d->fd);
  d->fd = -1;
}


//
// Frames
//

size_t
d101_frame(uint8_t *out, uint8_t cmd, const uint8_t *data, size_t length)
{
  uint8_t sum = (uint8_t)(cmd ^ length);

  out[0] = out[1] = 0x55;
  out[2] = cmd;
  out[3] = (uint8_t)length;
  for (size_t i = 0; i < length; i ++)
  {
    out[4 + i] = data[i];
    sum ^= data[i];
  }
  out[4 + length] = sum;
  out[5 + length] = out[6 + length] = 0xaa;
  return (length + 7);
}


static bool
send_all(d101_t *d, const uint8_t *data, size_t length)
{
  while (length > 0)
  {
    int sent = (int)send(d->fd, (const char *)data, (int)length, MSG_NOSIGNAL);

    if (sent < 0 && net_error() == NET_INTR)
      continue;
    if (sent <= 0)
      return (fail(d, D101_ERR_LINK, "The Bluetooth link broke while sending."));
    data += sent;
    length -= (size_t)sent;
  }
  return (true);
}


static void
drop(d101_t *d, size_t count)
{
  d->used -= count;
  memmove(d->buffer, d->buffer + count, d->used);
}


// Take one frame out of the buffer. Noise and damaged frames are skipped.
static bool
next_frame(d101_t *d, uint8_t *cmd, uint8_t *data, size_t *length)
{
  while (d->used >= 4)
  {
    size_t	size = d->buffer[3] + 7u;
    uint8_t	sum = 0;

    if (d->buffer[0] != 0x55 || d->buffer[1] != 0x55 || d->buffer[2] == 0x55)
    {
      drop(d, 1);
      continue;
    }
    if (d->used < size)
      return (false);
    for (size_t i = 2; i < size - 2; i ++)
      sum ^= d->buffer[i];		// Includes the checksum, so a good frame gives 0
    if (sum || d->buffer[size - 2] != 0xaa || d->buffer[size - 1] != 0xaa)
    {
      drop(d, 1);
      continue;
    }
    *cmd    = d->buffer[2];
    *length = size - 7;
    memcpy(data, d->buffer + 4, *length);
    drop(d, size);
    return (true);
  }
  return (false);
}


// Wait for a reply. Returns false with d->error == D101_OK if none came in time.
static bool
wait_reply(d101_t *d, uint8_t reply, uint8_t data[255], size_t *length, long timeout)
{
  int64_t	deadline = now_ms() + timeout;
  uint8_t	cmd;

  d->error = D101_OK;
  for (;;)
  {
    while (next_frame(d, &cmd, data, length))
    {
      if (cmd == reply)
        return (true);
      if (cmd == 0x00)
        return (fail(d, D101_ERR_REFUSED, "The printer does not support this command."));
      if (cmd == 0xdb && *length > 0 && data[0] == 1)
        return (fail(d, D101_ERR_COVER, "The cover is open."));
      if (cmd == 0xdb && *length > 0 && data[0] == 2)
        return (fail(d, D101_ERR_PAPER, "The printer has no labels."));
      if (cmd == 0xdb)
        return (fail(d, D101_ERR_REFUSED, "The printer reports error %d.", *length ? data[0] : 0));
    }

    struct pollfd	p = { .fd = d->fd, .events = POLLIN };
    int64_t		left = deadline - now_ms();
    int			got;

    if (left <= 0)
      return (false);
    if (poll(&p, 1, (int)left) <= 0)
      continue;
    got = (int)recv(d->fd, (char *)d->buffer + d->used, (int)(sizeof(d->buffer) - d->used), 0);
    if (got < 0 && net_error() == NET_INTR)
      continue;
    if (got <= 0)
      return (fail(d, D101_ERR_LINK, "The Bluetooth link broke."));
    d->used += (size_t)got;
  }
}


static bool
request(d101_t *d, uint8_t cmd, const uint8_t *data, size_t length, uint8_t reply,
        uint8_t answer[255], size_t *answer_length, long timeout)
{
  uint8_t	out[1 + D101_MAX_FRAME] = { 0x03 };
  size_t	size = d101_frame(out + 1, cmd, data, length);

  // Only the first frame of a session has the extra leading byte.
  if (!send_all(d, cmd == 0xc1 ? out : out + 1, cmd == 0xc1 ? size + 1 : size))
    return (false);
  if (wait_reply(d, reply, answer, answer_length, timeout))
    return (true);
  if (d->error == D101_OK)
    fail(d, D101_ERR_LINK, "The printer did not answer command 0x%02X.", cmd);
  return (false);
}


static bool
command(d101_t *d, uint8_t cmd, const uint8_t *data, size_t length, uint8_t reply, long timeout)
{
  uint8_t	answer[255];
  size_t	size;

  if (!request(d, cmd, data, length, reply, answer, &size, timeout))
    return (false);
  if (size < 1 || answer[0] != 1)
    return (fail(d, D101_ERR_REFUSED, "The printer refused command 0x%02X.", cmd));
  return (true);
}


static const uint8_t one[] = { 1 };


bool
d101_handshake(d101_t *d)
{
  static const uint8_t	get_model[] = { 8 };
  uint8_t		a[255];
  size_t		n;

  // The acceptance rule of PROTOCOL.md section 3.
  if (!request(d, 0xc1, one, 1, 0xc2, a, &n, 5000))
    return (false);
  if (n != 1 || a[0] != 0x03)
    return (fail(d, D101_ERR_MODEL, "Untested printer: connect reply 0x%02X.", n ? a[0] : 0));
  if (!request(d, 0x40, get_model, 1, 0x48, a, &n, 5000))
    return (false);
  if (n != 2 || a[0] != 0x0a || a[1] != 0x00)
    return (fail(d, D101_ERR_MODEL, "Untested printer: it is not a D101."));
  if (!request(d, 0xa5, one, 1, 0xb5, a, &n, 5000))
    return (false);
  if (n != 10)
    return (fail(d, D101_ERR_MODEL, "Untested printer: %d hardware bytes.", (int)n));
  if (a[2] || a[3])
    d->buffer_packets = (unsigned)(a[2] << 8 | a[3]);
  if (a[4] || a[5])
    d->block_rows = (unsigned)(a[4] << 8 | a[5]);
  return (true);
}


bool
d101_label_type(d101_t *d, int *type)
{
  uint8_t	a[255];
  size_t	n, pos = 8;

  *type = 0;
  if (!request(d, 0x1a, one, 1, 0x1b, a, &n, 5000))
    return (false);
  if (n <= 1)
    return (true);
  for (int i = 0; i < 2 && pos < n; i ++)	// Skip the barcode and the batch serial
    pos += 1u + a[pos];
  if (pos + 5 > n)
    return (fail(d, D101_ERR_REFUSED, "The roll data is incomplete."));
  *type = a[pos + 4];
  return (true);
}


bool
d101_calibrate(d101_t *d, d101_label_t label)
{
  uint8_t type = (uint8_t)label;

  return (command(d, 0x8e, &type, 1, 0x8f, 30000));
}


//
// Print job
//

static bool
print_status(d101_t *d, uint8_t a[255])
{
  size_t n;

  if (!request(d, 0xa3, one, 1, 0xb3, a, &n, 5000))
    return (false);
  if (n < 8)
    return (fail(d, D101_ERR_LINK, "The status reply is too short."));
  if (a[6])
    return (fail(d, D101_ERR_REFUSED, "The printer reports error code %d.", a[6]));
  return (true);
}


static bool
is_canceled(d101_t *d, const d101_job_t *job)
{
  if (!job->canceled || !job->canceled(job->data))
    return (false);
  fail(d, D101_ERR_CANCELED, "Canceled.");
  return (true);
}


// 1 = accepted, 0 = send again, -1 = error. Only the first path ran on hardware.
static int
wait_block(d101_t *d, unsigned last_row)
{
  uint8_t	a[255], ask[] = { (uint8_t)(last_row >> 8), (uint8_t)last_row, 1 };
  uint8_t	out[D101_MAX_FRAME];
  size_t	n;
  long		timeout = 5000;

  for (int tries = 0; tries <= 50; tries ++, timeout = 500)
  {
    if (tries)
    {
      sleep_ms(100);
      if (!send_all(d, out, d101_frame(out, 0x86, ask, sizeof(ask))))
        return (-1);
    }
    while (wait_reply(d, 0xd3, a, &n, timeout))
    {
      if (n != 3 || a[0] != ask[0] || a[1] != ask[1])
        continue;			// Late answer for another block
      if (a[2] == 1 || a[2] == 2)
        return (a[2] == 1);
      break;				// Not ready
    }
    if (d->error != D101_OK)
      return (-1);
  }
  fail(d, D101_ERR_LINK, "The printer did not acknowledge the image data.");
  return (-1);
}


static bool
send_page(d101_t *d, const d101_job_t *job, uint8_t *block)
{
  uint8_t	a[255];
  unsigned	last_done = 0;
  uint8_t	last_percent = 0;
  int64_t	changed;

  for (unsigned first = 0; first < job->height; first += d->block_rows)
  {
    unsigned	end = first + d->block_rows, packets;
    size_t	size;
    int		result = 0;

    if (end > job->height)
      end = job->height;
    size = d101_encode_block(job->rows, first, end, block, &packets);

    if (is_canceled(d, job))
      return (false);
    if (first)
    {
      int64_t deadline = now_ms() + 30000;

      for (;;)
      {
        if (!print_status(d, a))
          return (false);
        if ((unsigned)(a[4] << 8 | a[5]) > packets)
          break;
        if (now_ms() > deadline)
          return (fail(d, D101_ERR_REFUSED, "The printer buffer stays full."));
        sleep_ms(100);
      }
    }
    for (int tries = 0; tries < 11 && !result; tries ++)
    {
      if (!send_all(d, block, size) || (result = wait_block(d, end - 1)) < 0)
        return (false);
    }
    if (!result)
      return (fail(d, D101_ERR_REFUSED, "The printer keeps rejecting the image data."));
  }

  if (!command(d, 0xe3, one, 1, 0xe4, 5000))
    return (false);

  for (changed = now_ms(); ; sleep_ms(100))
  {
    unsigned done;

    if (!print_status(d, a))
      return (false);
    if ((done = (unsigned)(a[0] << 8 | a[1])) >= job->copies)
      return (true);
    if (is_canceled(d, job))
      return (false);
    if (done != last_done || a[2] != last_percent)
    {
      last_done    = done;
      last_percent = a[2];
      changed      = now_ms();
    }
    else if (now_ms() - changed > 15000)
      return (fail(d, D101_ERR_REFUSED, "The job does not advance. Check the paper and the cover."));
  }
}


bool
d101_print(d101_t *d, const d101_job_t *job)
{
  uint8_t	label = (uint8_t)job->label, density = (uint8_t)job->density;
  uint8_t	copies[] = { (uint8_t)(job->copies >> 8), (uint8_t)job->copies };
  uint8_t	size[] = { (uint8_t)(job->height >> 8), (uint8_t)job->height, 0, D101_DOTS,
			   copies[0], copies[1] };
  uint8_t	a[255], *block;
  bool		ok;

  if (job->height < 1 || job->height >= d->buffer_packets || job->copies < 1 ||
      job->copies > 65535 || job->density < 1 || job->density > 3 ||
      (job->label != D101_GAP && job->label != D101_TRANSPARENT))
    return (fail(d, D101_ERR_REFUSED, "Bad job settings."));
  if ((block = malloc(37u * d->block_rows)) == NULL)
    return (fail(d, D101_ERR_REFUSED, "Out of memory."));

  ok = command(d, 0x23, &label, 1, 0x33, 5000) &&
       command(d, 0x21, &density, 1, 0x31, 5000);
  if (ok)
  {
    ok = command(d, 0x01, copies, 2, 0x02, 5000) && print_status(d, a) &&
         command(d, 0x03, one, 1, 0x04, 5000) && command(d, 0x13, size, 6, 0x14, 5000) &&
         send_page(d, job, block);
    if (ok)
      ok = command(d, 0xf3, one, 1, 0xf4, 5000);
    else if (d->error != D101_ERR_LINK)
    {
      // Close the broken job so that the next one can start. Keep the first error.
      d101_t first = *d;

      command(d, 0xf3, one, 1, 0xf4, 2000);
      d->error = first.error;
      memcpy(d->message, first.message, sizeof(d->message));
    }
  }
  free(block);
  return (ok);
}


//
// Row encoder (PROTOCOL.md section 7)
//

static size_t
encode_row(uint8_t *out, unsigned first, unsigned repeat, const uint8_t *row)
{
  uint8_t	data[6 + D101_ROW_BYTES] = { (uint8_t)(first >> 8), (uint8_t)first };
  unsigned	dots = 0;

  for (int third = 0; third < 3; third ++)
  {
    for (int i = 0; i < 8; i ++)
      data[2 + third] += (uint8_t)__builtin_popcount(row[third * 8 + i]);
    dots += data[2 + third];
  }
  if (!dots)
  {
    data[2] = (uint8_t)repeat;
    return (d101_frame(out, 0x84, data, 3));
  }
  data[5] = (uint8_t)repeat;
  if (dots <= 5)
  {
    size_t length = 6;

    for (unsigned x = 0; x < D101_DOTS; x ++)
    {
      if (row[x / 8] & (0x80 >> (x & 7)))
      {
        data[length ++] = 0;
        data[length ++] = (uint8_t)x;
      }
    }
    return (d101_frame(out, 0x83, data, length));
  }
  memcpy(data + 6, row, D101_ROW_BYTES);
  return (d101_frame(out, 0x85, data, sizeof(data)));
}


size_t
d101_encode_block(const uint8_t *rows, unsigned first, unsigned end, uint8_t *out,
                  unsigned *packets)
{
  size_t size = 0;

  *packets = 0;
  while (first < end)
  {
    const uint8_t	*row = rows + first * D101_ROW_BYTES;
    unsigned		run = 1;

    while (first + run < end && run < 255 && !memcmp(row, row + run * D101_ROW_BYTES, D101_ROW_BYTES))
      run ++;
    size += encode_row(out + size, first, run, row);
    first += run;
    (*packets) ++;
  }
  return (size);
}


//
// Page renderer
//

// True where black and white meet: smooth letter edges, which dithering would fray.
static bool
text_edge(const uint8_t *grey, unsigned width, unsigned height, unsigned x, unsigned y)
{
  bool dark = false, light = false;

  for (unsigned v = y ? y - 1 : 0; v <= y + 1 && v < height; v ++)
  {
    for (unsigned u = x ? x - 1 : 0; u <= x + 1 && u < width; u ++)
    {
      dark  |= grey[v * width + u] < 48;
      light |= grey[v * width + u] >= 208;
    }
  }
  return (dark && light);
}


// Turn 8-bit grey into 0 or 255.
void
d101_dither(uint8_t *grey, unsigned width, unsigned height, d101_dither_t method)
{
  static const struct { int8_t dx, dy; uint8_t weight; } kernels[2][6] = {
    { { 1, 0, 6 }, { 2, 0, 6 }, { -1, 1, 6 }, { 0, 1, 6 }, { 1, 1, 6 }, { 0, 2, 6 } },	// 1/8 each
    { { 1, 0, 21 }, { -1, 1, 9 }, { 0, 1, 15 }, { 1, 1, 3 } }				// 7 3 5 1
  };
  size_t	stride = width + 3;
  int		*error = NULL;
  uint8_t	*source = NULL;

  if (method != D101_THRESHOLD)
  {
    error  = calloc(stride * 3, sizeof(int));	// Three rows, in 1/48 of a grey level
    source = malloc((size_t)width * height);
    if (source)
      memcpy(source, grey, (size_t)width * height);
  }

  for (unsigned y = 0; y < height; y ++, grey += width)
  {
    for (unsigned x = 0; x < width; x ++)
    {
      int level = grey[x] * 48 + (error ? error[y % 3 * stride + x + 1] : 0);
      int value = level >= 128 * 48 ? 255 : 0;

      if (source && text_edge(source, width, height, x, y))
      {
        grey[x] = grey[x] >= 128 ? 255 : 0;
        continue;
      }
      grey[x] = (uint8_t)value;
      if (!error || (level -= value * 48) == 0)
        continue;
      for (int i = 0; i < 6 && kernels[method][i].weight; i ++)
        error[(y + (unsigned)kernels[method][i].dy) % 3 * stride + x + 1 +
              (size_t)(ptrdiff_t)kernels[method][i].dx] += level * kernels[method][i].weight / 48;
    }
    if (error)
      memset(error + y % 3 * stride, 0, stride * sizeof(int));
  }
  free(error);
  free(source);
}


// Turn, place, shift and crop a black-and-white image to 192 columns.
// A wide image is in reading direction: its left edge is printed first.
uint8_t *
d101_page(const uint8_t *grey, unsigned width, unsigned height, int offset_x, int offset_y,
          unsigned *rows)
{
  bool		wide = width > height && width > D101_DOTS + 8;
  int		length = (int)(wide ? width : height), across = (int)(wide ? height : width);
  // A wide label is centred under the head. A narrower one sits at the side of column 191.
  int		top = across > D101_DOTS ? (across - D101_DOTS) / 2 :
		      across >= 110 && across <= 113 ? D101_EDGE_14MM : 0;
  uint8_t	*page = calloc((size_t)length, D101_ROW_BYTES);

  *rows = (unsigned)length;
  if (!page)
    return (NULL);
  // (x, y) is the position on the label in reading direction.
  for (int y = 0; y < across; y ++)
  {
    int column = D101_DOTS - 1 - (y - top + offset_y);

    if (column < 0 || column >= D101_DOTS)
      continue;
    for (int x = 0; x < length; x ++)
    {
      int row = x + offset_x;

      if (row < 0 || row >= length)
        continue;
      if (grey[wide ? y * length + x : x * across + across - 1 - y] < 128)
        page[row * D101_ROW_BYTES + column / 8] |= (uint8_t)(0x80 >> (column & 7));
    }
  }
  return (page);
}
