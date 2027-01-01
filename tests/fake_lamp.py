"""A simulated lamp that behaves as the protocol notes describe."""


class FakeLamp:
    """Stands in for the Bluetooth client and for the lamp behind it."""

    def __init__(self, password="1234"):
        self.password = bytes(int(digit) for digit in password)
        self.is_connected = True
        self.callback = None
        self.logged_in = False
        self.protected = True
        self.auto = False
        # The last manual level. Like the real lamp, this one also reports it with
        # Auto on, whatever the schedule does.
        self.level = 80
        self.mode = 2
        # Raw (hour, minute, level) points for the five custom modes.
        self.schedules = {mode: [(8, 0, 72), (20, 0, 0)] for mode in range(2, 7)}
        self.clock = None
        self.writes = []
        # Switches for things that go wrong.
        self.ignore_schedule_writes = False
        self.ignore_status_writes = False
        self.truncate_replies = False
        self.drop_link_after_schedule_write = False
        self.ignore_lock_writes = False
        self.lock_result = 1  # None sends no reply
        self.drop_link_after_lock_write = False

    async def start_notify(self, characteristic, callback):
        self.callback = callback

    async def stop_notify(self, characteristic):
        pass

    async def disconnect(self):
        self.is_connected = False

    async def write_gatt_char(self, characteristic, packet, response=False):
        packet = bytes(packet)
        self.writes.append(packet)
        family, operation = packet[:2]
        assert len(packet) == (152 if (family, operation) == (3, 0xF1) else 16)
        assert packet[-1] == family << 4

        if (family, operation) == (0x05, 0xF0):
            self.logged_in = packet[3:7] == self.password
            self.reply([0x05, 0xF0, int(self.logged_in), *packet[3:7], int(self.protected)])
        elif (family, operation) == (0x02, 0x0F):
            self.reply([0x02, 0xF0, int(self.auto), self.level, self.mode])
        elif self.protected and not self.logged_in:
            return
        elif (family, operation) == (0x01, 0x0F):
            self.clock = packet[2:10]
        elif (family, operation) == (0x02, 0xF1):
            if not self.ignore_status_writes:
                self.auto = packet[2] == 1
                self.level, self.mode = packet[3], packet[4]
        elif (family, operation) == (0x03, 0x0F):
            # The built-in cycles do not answer.
            if packet[2] in self.schedules:
                self.reply_schedule(packet[2])
        elif (family, operation) == (0x03, 0xF1):
            assert packet[148:] == bytes([0x0F, 0, 0, 0x30])
            if not self.ignore_schedule_writes:
                self.schedules[packet[2]] = [
                    (packet[i] & 0x7F, packet[i + 1], packet[i + 2])
                    for i in range(4, 4 + packet[3] * 3, 3)
                ]
            # Writing a schedule activates its mode.
            self.auto, self.mode, self.level = True, packet[2], 33
            self.reply([0x02, 0xF0, 1, self.level, self.mode])
            if self.drop_link_after_schedule_write:
                self.drop_link_after_schedule_write = False
                self.is_connected = False
        elif (family, operation) in ((0x05, 0x0F), (0x06, 0xF2)):
            if not self.ignore_lock_writes:
                if family == 0x05:
                    self.password = packet[3:7]
                else:
                    self.protected = packet[7] == 1
            if self.drop_link_after_lock_write:
                self.drop_link_after_lock_write = False
                self.is_connected = False
            elif self.lock_result is not None:
                # The real lamp also echoes the packet, password included.
                self.reply([family, operation, self.lock_result, *packet[3:7]])
        else:
            raise AssertionError(f"Unexpected packet {packet.hex()}")

    def reply(self, data):
        self.callback(None, bytearray([*data, *([0] * (16 - len(data)))]))

    def reply_schedule(self, mode):
        points = self.schedules[mode]
        data = [0x03, 0xF0, mode, len(points)]
        for hour, minute, level in points:
            data += [hour | 0x80, minute, level]
        if self.truncate_replies:
            data = data[:-3]
        self.callback(None, bytearray(data))

    def sent(self, family, operation):
        return [p for p in self.writes if p[:2] == bytes([family, operation])]
