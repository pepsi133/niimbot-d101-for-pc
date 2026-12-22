// NIIMBOT D101 protocol, row encoder and page renderer (docs/PROTOCOL.md).

#ifndef D101_H
#define D101_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum
{
  D101_DOTS = 192,		// Dots across the print head
  D101_ROW_BYTES = 24,
  D101_BLOCK_ROWS = 200,
  D101_EDGE_14MM = 11,		// Dots of a 14 mm label beyond column 191 (docs/MEASURING.md)
  D101_MAX_FRAME = 262
};

typedef enum
{
  D101_OK,
  D101_ERR_CONNECT,		// Printer off, out of range, or used by another host
  D101_ERR_PAIRING,
  D101_ERR_LINK,		// Link broke or no reply
  D101_ERR_MODEL,		// Handshake differs from the tested printer
  D101_ERR_COVER,
  D101_ERR_PAPER,
  D101_ERR_REFUSED,
  D101_ERR_CANCELED
} d101_error_t;

typedef enum { D101_GAP = 1, D101_TRANSPARENT = 5 } d101_label_t;

typedef enum { D101_ATKINSON, D101_FLOYD_STEINBERG, D101_THRESHOLD } d101_dither_t;

typedef struct
{
  int		fd;
  char		address[18];	// Bluetooth address, empty for other links
  uint8_t	buffer[2 * D101_MAX_FRAME];
  size_t	used;
  unsigned	buffer_packets, block_rows;
  d101_error_t	error;		// Last error
  char		message[128];	// Text for the user
} d101_t;

typedef struct
{
  const uint8_t	*rows;		// 24 bytes per row, row 0 first, MSB is column 0, 1 is black
  unsigned	height, copies;
  int		density;	// 1-3
  d101_label_t	label;
  bool		(*canceled)(void *data);
  void		*data;
} d101_job_t;

// Connection. The struct is ready for use after d101_connect or d101_attach.
bool	d101_connect(d101_t *d, const char *address);
void	d101_attach(d101_t *d, int fd);
void	d101_close(d101_t *d);

bool	d101_handshake(d101_t *d);
bool	d101_label_type(d101_t *d, int *type);	// 0 if the roll has no RFID tag
bool	d101_calibrate(d101_t *d, d101_label_t label);
bool	d101_print(d101_t *d, const d101_job_t *job);

// Pure functions.
size_t	d101_frame(uint8_t *out, uint8_t cmd, const uint8_t *data, size_t length);
size_t	d101_encode_block(const uint8_t *rows, unsigned first, unsigned end, uint8_t *out,
			  unsigned *packets);	// out: 37 bytes per row
void	d101_dither(uint8_t *grey, unsigned width, unsigned height, d101_dither_t method);
uint8_t	*d101_page(const uint8_t *grey, unsigned width, unsigned height, int offset_x,
		   int offset_y, unsigned *rows);	// malloc'ed; offsets in dots

#endif // !D101_H
