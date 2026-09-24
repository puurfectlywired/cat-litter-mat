import spidev

# APA-106 LED connected to GPIO 10 (SPI MOSI)
spi = spidev.SpiDev()
spi.open(0, 1)
spi.max_speed_hz = 2924000


def encode_byte(value):
    bits = []

    # Send each bit MSB first
    for bit in range(7, -1, -1):

        if value & (1 << bit):
            # Logic 1
            bits.extend([1, 1, 1, 1, 0])
        else:
            # Logic 0
            bits.extend([1, 0, 0, 0, 0])

    # Pack bits into bytes for SPI
    encoded = []

    for i in range(0, len(bits), 8):
        byte = 0

        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit

        encoded.append(byte)

    return encoded


def set_led(r, g, b):

    data = []

    data += encode_byte(r)
    data += encode_byte(g)
    data += encode_byte(b)

    # Latch/reset time
    data += [0] * 25

    spi.xfer2(data)


def led_red():
    set_led(80, 0, 0)


def led_green():
    set_led(0, 80, 0)


def led_blue():
    set_led(0, 0, 80)


def led_off():
    set_led(0, 0, 0)


def close_led():
    led_off()
    spi.close()
