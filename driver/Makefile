CFLAGS ?= -O2 -g
CFLAGS += -std=gnu11 -Wall -Wextra -Wconversion -Wno-sign-conversion
PAPPL_CFLAGS := $(shell pkg-config --cflags pappl)
PAPPL_LIBS := $(shell pkg-config --libs pappl) -lcups
PREFIX ?= /usr/local

all: niimbot-d101-app

niimbot-d101-app: app.c d101.c d101.h
	$(CC) $(CFLAGS) $(PAPPL_CFLAGS) $(LDFLAGS) -o $@ app.c d101.c $(PAPPL_LIBS)

# Adds device addresses like d101://test:PORT, a fake printer on localhost.
niimbot-d101-app-test: app.c d101.c d101.h
	$(CC) $(CFLAGS) -fsanitize=address,undefined -DD101_TEST_TRANSPORT $(PAPPL_CFLAGS) $(LDFLAGS) \
		-o $@ app.c d101.c $(PAPPL_LIBS)

test_d101: test_d101.c d101.c d101.h
	$(CC) $(CFLAGS) -fsanitize=address,undefined -o $@ test_d101.c d101.c

install: niimbot-d101-app
	install -D -m 755 niimbot-d101-app $(DESTDIR)$(PREFIX)/bin/niimbot-d101-app
	install -d $(DESTDIR)$(PREFIX)/lib/systemd/user
	sed 's|@BINDIR@|$(PREFIX)/bin|' niimbot-d101-app.service \
		> $(DESTDIR)$(PREFIX)/lib/systemd/user/niimbot-d101-app.service

uninstall:
	rm -f $(DESTDIR)$(PREFIX)/bin/niimbot-d101-app
	rm -f $(DESTDIR)$(PREFIX)/lib/systemd/user/niimbot-d101-app.service

clean:
	rm -f niimbot-d101-app niimbot-d101-app-test test_d101

.PHONY: all install uninstall clean
