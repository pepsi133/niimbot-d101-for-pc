// Offline checks: test_d101 encode FILE.pbm | page WIDTH HEIGHT OX OY METHOD < grey

#include "d101.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>


int
main(int argc, char *argv[])
{
  if (argc == 3 && !strcmp(argv[1], "encode"))
  {
    FILE	*fp = fopen(argv[2], "rb");
    unsigned	width, height, packets;

    if (!fp || fscanf(fp, "P4 %u %u", &width, &height) != 2 || width != D101_DOTS)
      return (1);
    fgetc(fp);
    uint8_t	*rows = malloc(height * D101_ROW_BYTES), *out = malloc(37u * D101_BLOCK_ROWS);
    if (fread(rows, D101_ROW_BYTES, height, fp) != height)
      return (1);
    for (unsigned first = 0; first < height; first += D101_BLOCK_ROWS)
    {
      unsigned	end = first + D101_BLOCK_ROWS < height ? first + D101_BLOCK_ROWS : height;
      size_t	size = d101_encode_block(rows, first, end, out, &packets);

      for (size_t i = 0; i < size; i ++)
        printf("%02x", out[i]);
    }
    free(rows);
    free(out);
    fclose(fp);
    return (0);
  }
  if (argc == 7 && !strcmp(argv[1], "page"))
  {
    unsigned	width = (unsigned)atoi(argv[2]), height = (unsigned)atoi(argv[3]), rows;
    uint8_t	*grey = malloc((size_t)width * height), *page;

    if (fread(grey, width, height, stdin) != height)
      return (1);
    d101_dither(grey, width, height, (d101_dither_t)atoi(argv[6]));
    page = d101_page(grey, width, height, atoi(argv[4]), atoi(argv[5]), &rows);
    fwrite(page, D101_ROW_BYTES, rows, stdout);
    free(grey);
    free(page);
    return (0);
  }
  return (2);
}
