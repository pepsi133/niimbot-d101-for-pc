"""A stand-in for the printer. Run it as a script to serve it on a localhost TCP port."""

import socketserver
import sys
from pathlib import Path

from niimbot_d101.frame import FrameReader, build

ROW_CMDS = (0x83, 0x84, 0x85)
REPLIES = {0x01: 0x02, 0x03: 0x04, 0xE3: 0xE4, 0xF3: 0xF4, 0x8E: 0x8F, 0x13: 0x14}


class FakePrinter:
    """Answers like the real printer. Attributes switch faults on."""

    def __init__(self):
        self.reader, self.out, self.sent = FrameReader(), [], []
        self.connect_reply, self.hw_info = b"\x03", bytes.fromhex("303006a400c80000000a")
        self.roll = bytes(8) + b"\x03123" + b"\x01S" + bytes.fromhex("00fc000905")
        self.cover_open = self.stuck = self.closed = False
        self.fail_after = None  # open the cover after this many jobs
        self.acks = []  # D3 states for the next blocks; None sends nothing
        self.copies = self.polls = self.last_row = 0
        self.settings, self.rows, self.jobs = {}, {}, []

    def reply(self, cmd, data):
        self.out.append(build(cmd, data))

    def _rows(self, cmd, d):
        first, repeat = int.from_bytes(d[:2], "big"), d[2] if cmd == 0x84 else d[5]
        row = 0
        if cmd == 0x85:
            row = int.from_bytes(d[6:], "big")
        elif cmd == 0x83:
            row = sum(1 << 191 - int.from_bytes(d[i : i + 2], "big") for i in range(6, len(d), 2))
        for y in range(first, first + repeat):
            assert y not in self.rows, f"row {y} was sent twice"
            self.rows[y] = row.to_bytes(24, "big")
        self.last_row = first + repeat - 1

    def write(self, data):
        rows = False
        for frame in self.reader.feed(data):
            self.sent.append(frame.cmd)
            cmd, d = frame.cmd, frame.data
            if cmd in ROW_CMDS:
                rows = True
                self._rows(cmd, d)
            elif cmd == 0xC1:
                self.reply(0xC2, self.connect_reply)
            elif cmd == 0x40:
                self.reply(0x48, b"\x0a\x00")
            elif cmd == 0xA5:
                self.reply(0xB5, self.hw_info)
            elif cmd == 0x1A:
                self.reply(0x1B, self.roll)
            elif cmd == 0x01 and (self.cover_open or len(self.jobs) == self.fail_after):
                self.reply(0xDB, b"\x01")
            elif cmd == 0xA3:
                self.polls += 0xE3 in self.sent and not self.stuck
                done = min(self.polls, self.copies).to_bytes(2, "big")
                self.reply(0xB3, done + bytes.fromhex("000006a30000"))
            elif cmd == 0x86:
                self.reply(0xD3, d[:2] + b"\x01")
            else:
                self._control(cmd, d)
        if rows:
            state = self.acks.pop(0) if self.acks else 1
            if state == 2:  # the host sends this block again
                start = self.last_row // 200 * 200
                self.rows = {y: row for y, row in self.rows.items() if y < start}
            if state is not None:
                self.reply(0xD3, self.last_row.to_bytes(2, "big") + bytes([state]))

    def _control(self, cmd, d):
        if cmd in (0x23, 0x21):
            self.settings[cmd] = d[0]
        elif cmd == 0x01:
            self.copies, self.polls, self.rows = int.from_bytes(d, "big"), 0, {}
        elif cmd == 0x13:
            assert d[2:4] == b"\x00\xc0" and int.from_bytes(d[4:6], "big") == self.copies
            self.settings["height"] = int.from_bytes(d[:2], "big")
        elif cmd == 0xE3:
            assert sorted(self.rows) == list(range(self.settings["height"]))
            page = b"".join(row for _, row in sorted(self.rows.items()))
            self.jobs.append((self.copies, self.settings[0x21], self.settings[0x23], page))
        self.reply(REPLIES.get(cmd, cmd + 0x10), b"\x01")

    def read(self, timeout):
        return self.out.pop(0) if self.out else b""

    def close(self):
        self.closed = True


def serve(port: int, folder: Path) -> None:
    """Save every page as job-N.pbm and print one line per job. Open the cover with a file."""
    count = 0

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            nonlocal count
            printer = FakePrinter()
            print("connect", flush=True)
            while data := self.request.recv(65536):
                printer.cover_open = (folder / "cover-open").exists()
                printer.write(data)
                self.request.sendall(b"".join(printer.out))
                printer.out.clear()
                if 0x8E in printer.sent:
                    print("calibrate", flush=True)
                    printer.sent.clear()
                for copies, density, label, page in printer.jobs:
                    count += 1
                    height = len(page) // 24
                    (folder / f"job-{count}.pbm").write_bytes(b"P4\n192 %d\n" % height + page)
                    print(f"job {count} {copies=} {density=} {label=} {height=}", flush=True)
                printer.jobs.clear()
            print("disconnect", flush=True)

    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]), Path(sys.argv[2]))
