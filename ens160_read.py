#!/usr/bin/env python3
"""
SparkFun Environmental Combo Breakout (ENS160 / BME280) を Raspberry Pi で読むサンプル
- ENS160: データシート SC-001224-DS-7 (v1.1) のレジスタ仕様に準拠
- BME280: 基板上の温湿度を ENS160 の補正 (TEMP_IN / RH_IN) に自動で渡す

使い方:
    python3 ens160_read.py                 # ENS160=0x53, BME280=0x77 (基板の既定)
    python3 ens160_read.py --addr 0x52     # ENS ADR ジャンパを 0x52 側にした場合
    python3 ens160_read.py --bme-addr 0x76 # BME ADR ジャンパを閉じた場合
    python3 ens160_read.py --no-bme --temp 24.5 --rh 45   # 補正値を手で与える
"""
import argparse
import json
import struct
import sys
import time
import urllib.request

from smbus2 import SMBus


class BME280:
    """Bosch BME280 (温度・湿度・気圧)。補正計算は Bosch データシートの浮動小数点版。"""

    def __init__(self, bus: SMBus, addr: int = 0x77):
        self.bus = bus
        self.addr = addr

    def begin(self) -> None:
        chip_id = self.bus.read_byte_data(self.addr, 0xD0)
        if chip_id != 0x60:
            raise RuntimeError(f"BME280 の chip ID が想定外です: 0x{chip_id:02X}")
        self._load_calibration()
        self.bus.write_byte_data(self.addr, 0xF2, 0x01)  # ctrl_hum: 湿度 x1 (ctrl_meas より先に書く)
        self.bus.write_byte_data(self.addr, 0xF5, 0xA0)  # config: standby 1000ms, filter off
        self.bus.write_byte_data(self.addr, 0xF4, 0x27)  # ctrl_meas: 温度 x1, 気圧 x1, normal mode
        time.sleep(0.05)

    def _load_calibration(self) -> None:
        c1 = bytes(self.bus.read_i2c_block_data(self.addr, 0x88, 26))
        (self.T1, self.T2, self.T3,
         self.P1, self.P2, self.P3, self.P4, self.P5,
         self.P6, self.P7, self.P8, self.P9) = struct.unpack("<HhhHhhhhhhhh", c1[:24])
        self.H1 = c1[25]
        c2 = self.bus.read_i2c_block_data(self.addr, 0xE1, 7)
        self.H2 = struct.unpack("<h", bytes(c2[0:2]))[0]
        self.H3 = c2[2]
        h4 = (c2[3] << 4) | (c2[4] & 0x0F)
        h5 = (c2[5] << 4) | (c2[4] >> 4)
        self.H4 = h4 - 4096 if h4 & 0x800 else h4
        self.H5 = h5 - 4096 if h5 & 0x800 else h5
        self.H6 = c2[6] - 256 if c2[6] & 0x80 else c2[6]

    def _comp_temp(self, adc_t: int) -> tuple[float, float]:
        v1 = (adc_t / 16384.0 - self.T1 / 1024.0) * self.T2
        v2 = ((adc_t / 131072.0 - self.T1 / 8192.0) ** 2) * self.T3
        t_fine = v1 + v2
        return t_fine / 5120.0, t_fine

    def _comp_press(self, adc_p: int, t_fine: float) -> float:
        v1 = t_fine / 2.0 - 64000.0
        v2 = v1 * v1 * self.P6 / 32768.0
        v2 = v2 + v1 * self.P5 * 2.0
        v2 = v2 / 4.0 + self.P4 * 65536.0
        v1 = (self.P3 * v1 * v1 / 524288.0 + self.P2 * v1) / 524288.0
        v1 = (1.0 + v1 / 32768.0) * self.P1
        if v1 == 0:
            return 0.0
        p = 1048576.0 - adc_p
        p = (p - v2 / 4096.0) * 6250.0 / v1
        v1 = self.P9 * p * p / 2147483648.0
        v2 = p * self.P8 / 32768.0
        return p + (v1 + v2 + self.P7) / 16.0  # Pa

    def _comp_hum(self, adc_h: int, t_fine: float) -> float:
        h = t_fine - 76800.0
        h = (adc_h - (self.H4 * 64.0 + self.H5 / 16384.0 * h)) * (
            self.H2 / 65536.0 * (1.0 + self.H6 / 67108864.0 * h * (1.0 + self.H3 / 67108864.0 * h)))
        h = h * (1.0 - self.H1 * h / 524288.0)
        return min(max(h, 0.0), 100.0)

    def read(self) -> tuple[float, float, float]:
        """(温度 °C, 湿度 %RH, 気圧 hPa) を返す"""
        d = self.bus.read_i2c_block_data(self.addr, 0xF7, 8)
        adc_p = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        adc_t = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        adc_h = (d[6] << 8) | d[7]
        t, t_fine = self._comp_temp(adc_t)
        return t, self._comp_hum(adc_h, t_fine), self._comp_press(adc_p, t_fine) / 100.0

# ---- レジスタ (データシート Table 16) ----
REG_PART_ID = 0x00      # 2byte, little endian, 0x0160
REG_OPMODE = 0x10
REG_CONFIG = 0x11
REG_COMMAND = 0x12
REG_TEMP_IN = 0x13      # 2byte, Kelvin*64
REG_RH_IN = 0x15        # 2byte, %RH*512
REG_DEVICE_STATUS = 0x20
REG_DATA_AQI = 0x21     # 1byte (bit0-2)
REG_DATA_TVOC = 0x22    # 2byte, ppb
REG_DATA_ECO2 = 0x24    # 2byte, ppm
REG_DATA_T = 0x30
REG_DATA_RH = 0x32
REG_GPR_READ = 0x48     # 8byte

# ---- OPMODE ----
OPMODE_DEEP_SLEEP = 0x00
OPMODE_IDLE = 0x01
OPMODE_STANDARD = 0x02
OPMODE_RESET = 0xF0

# ---- COMMAND (IDLE 中のみ有効) ----
CMD_NOP = 0x00
CMD_GET_APPVER = 0x0E
CMD_CLRGPR = 0xCC

VALIDITY_TEXT = {
    0: "OK",
    1: "Warm-Up (電源投入後 約3分)",
    2: "Initial Start-Up (初回通電後 約1時間)",
    3: "Invalid output",
}
AQI_TEXT = {1: "Excellent", 2: "Good", 3: "Moderate", 4: "Poor", 5: "Unhealthy"}


class ENS160:
    def __init__(self, bus: SMBus, addr: int = 0x53):
        self.bus = bus
        self.addr = addr

    # --- 低レベルアクセス ---
    def _read(self, reg: int, n: int) -> list[int]:
        # ENS160 はオートインクリメント対応なので連続読み出しが可能
        return self.bus.read_i2c_block_data(self.addr, reg, n)

    def _write(self, reg: int, data: list[int]) -> None:
        self.bus.write_i2c_block_data(self.addr, reg, data)

    def _read_u16(self, reg: int) -> int:
        lo, hi = self._read(reg, 2)
        return lo | (hi << 8)

    # --- 機能 ---
    def part_id(self) -> int:
        return self._read_u16(REG_PART_ID)

    def set_opmode(self, mode: int) -> None:
        self._write(REG_OPMODE, [mode])

    def command(self, cmd: int) -> None:
        self._write(REG_COMMAND, [cmd])

    def status(self) -> int:
        return self._read(REG_DEVICE_STATUS, 1)[0]

    def firmware_version(self) -> tuple[int, int, int]:
        # COMMAND は IDLE モード中でないと実行されない
        self.command(CMD_CLRGPR)
        time.sleep(0.01)
        self.command(CMD_GET_APPVER)
        time.sleep(0.01)
        gpr = self._read(REG_GPR_READ, 8)
        return gpr[4], gpr[5], gpr[6]

    def set_compensation(self, temp_c: float, rh_percent: float) -> None:
        t = int(round((temp_c + 273.15) * 64))
        rh = int(round(rh_percent * 512))
        # LSB→MSB の順で 1 トランザクションで書く(MSB 書き込みで反映される)
        self._write(REG_TEMP_IN, [t & 0xFF, (t >> 8) & 0xFF])
        self._write(REG_RH_IN, [rh & 0xFF, (rh >> 8) & 0xFF])

    def compensation_in_use(self) -> tuple[float, float]:
        t = self._read_u16(REG_DATA_T) / 64 - 273.15
        rh = self._read_u16(REG_DATA_RH) / 512
        return t, rh

    def read_data(self) -> tuple[int, int, int]:
        # 0x21(AQI) から 0x25(eCO2 MSB) まで 5byte を一括で読む
        d = self._read(REG_DATA_AQI, 5)
        aqi = d[0] & 0x07
        tvoc = d[1] | (d[2] << 8)
        eco2 = d[3] | (d[4] << 8)
        return aqi, tvoc, eco2

    def begin(self) -> None:
        pid = self.part_id()
        if pid != 0x0160:
            raise RuntimeError(f"PART_ID が想定外です: 0x{pid:04X} (期待値 0x0160)")
        self.set_opmode(OPMODE_RESET)
        time.sleep(0.01)
        self.set_opmode(OPMODE_IDLE)
        time.sleep(0.01)


# 学校などでプロキシが設定されていても、同じネットワーク内のサーバには直接送る
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_sent_ok = False


def send_to_server(url: str, tvoc: int, validity: int) -> None:
    """TVOC をサーバへ JSON で POST する。失敗しても計測は止めない。"""
    global _sent_ok
    body = json.dumps({
        "time": time.time(),
        "tvoc": tvoc,
        "validity": VALIDITY_TEXT[validity],
    }).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with _opener.open(req, timeout=2) as res:
            if not _sent_ok:  # 最初に成功したときだけ知らせる
                print(f"送信OK: {url} (HTTP {res.status})")
                _sent_ok = True
    except OSError as e:
        print(f"送信失敗: {url} → {e}", file=sys.stderr)


def main() -> int:
    ap = argparse.ArgumentParser(description="ENS160 reader")
    ap.add_argument("--bus", type=int, default=1, help="I2C バス番号 (既定 1)")
    ap.add_argument("--addr", type=lambda s: int(s, 0), default=0x53,
                    help="I2C アドレス 0x53 または 0x52 (既定 0x53)")
    ap.add_argument("--bme-addr", type=lambda s: int(s, 0), default=0x77,
                    help="BME280 のアドレス 0x77 または 0x76 (既定 0x77)")
    ap.add_argument("--no-bme", action="store_true", help="BME280 を使わない")
    ap.add_argument("--temp", type=float, help="補正用の周囲温度 [°C] (--no-bme 時)")
    ap.add_argument("--rh", type=float, help="補正用の相対湿度 [%%] (--no-bme 時)")
    ap.add_argument("--server", help="送信先 URL (例: http://localhost:5000/api/data)")
    args = ap.parse_args()

    with SMBus(args.bus) as bus:
        s = ENS160(bus, args.addr)
        s.begin()
        print(f"PART_ID   : 0x{s.part_id():04X}")
        major, minor, rel = s.firmware_version()
        print(f"Firmware  : {major}.{minor}.{rel}")

        bme = None
        if not args.no_bme:
            try:
                bme = BME280(bus, args.bme_addr)
                bme.begin()
                print(f"BME280    : 0x{args.bme_addr:02X} で検出、温湿度補正に使用します")
            except (OSError, RuntimeError) as e:
                print(f"BME280    : 使用しません ({e})")
                bme = None

        env = None
        if bme:
            env = bme.read()
            s.set_compensation(env[0], env[1])
        elif args.temp is not None and args.rh is not None:
            s.set_compensation(args.temp, args.rh)
        t, rh = s.compensation_in_use()
        print(f"補正値     : {t:.2f} °C / {rh:.1f} %RH")

        if args.server:
            print(f"送信先    : {args.server}")
        else:
            print("送信先    : なし (--server を付けると送信します)")

        s.set_opmode(OPMODE_STANDARD)
        print("STANDARD モードで計測開始 (Ctrl+C で終了)\n")

        last_comp = time.monotonic()
        try:
            while True:
                # BME280 の値で 10 秒ごとに補正値を更新 (TEMP_IN/RH_IN は動作中も書き込み可)
                if bme and time.monotonic() - last_comp >= 10:
                    env = bme.read()
                    s.set_compensation(env[0], env[1])
                    last_comp = time.monotonic()

                st = s.status()
                if st & 0x40:  # STATER
                    print("エラー: DEVICE_STATUS の STATER ビットが立っています", file=sys.stderr)
                if st & 0x02:  # NEWDAT
                    validity = (st >> 2) & 0x03
                    aqi, tvoc, eco2 = s.read_data()
                    print(f"{time.strftime('%H:%M:%S')}  TVOC={tvoc:5d} ppb  [{VALIDITY_TEXT[validity]}]")
                    if args.server:
                        send_to_server(args.server, tvoc, validity)
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        finally:
            s.set_opmode(OPMODE_IDLE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
