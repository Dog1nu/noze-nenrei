
import qwiic_ens160
import sys
from time import sleep

def run_example():

    print("\nSparkFun Qwiic ENS160 テストプログラム\n")

    myEns = qwiic_ens160.QwiicENS160()

    if not myEns.is_connected():
        print("ENS160が接続されていません。配線やI2C設定を確認してください。", file=sys.stderr)
        return

    myEns.begin()

    myEns.set_operating_mode(myEns.kOpModeReset)
    sleep(0.1)
    myEns.set_operating_mode(myEns.kOpModeStandard)

    # ステータス確認
    ensStatus = myEns.get_flags()
    print(f"ガスセンサーステータス: {ensStatus}")

    try:
        while True:

            if myEns.check_data_status():

                aqi = myEns.get_aqi()
                tvoc = myEns.get_tvoc()
                eco2 = myEns.get_eco2()
                status = myEns.get_flags()

                print(
                    f"AQI (1-5): {aqi} | "
                    f"TVOC: {tvoc} ppb | "
                    f"eCO2: {eco2} ppm | "
                    f"Status: {status}"
                )

            sleep(1)

    except KeyboardInterrupt:
        print("\n測定を終了します。")


if __name__ == '__main__':
    run_example()

