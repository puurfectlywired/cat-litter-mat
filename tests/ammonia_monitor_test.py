import time

from ammonia_monitor import (
    load_calibration,
    calibrate_clean,
    get_status
)

from led_status import (
    led_off,
    set_normal,
    set_ammonia_alert
)


print()
print("SMART LITTER MAT - AMMONIA MONITOR TEST")
print("========================================")
print()


try:

    # ----------------------------------------
    # LOAD OR CREATE CLEAN BASELINE
    # ----------------------------------------

    if load_calibration():

        print()
        print("Existing clean calibration loaded.")

    else:

        print()
        print("No calibration found.")
        print("Make sure CLEAN litter is in position.")
        print()

        input(
            "Press ENTER to begin the 5-minute clean calibration..."
        )

        calibrate_clean()


    # ----------------------------------------
    # NORMAL MONITORING
    # ----------------------------------------

    print()
    print("Starting MQ137 monitoring...")
    print()

    while True:

        result = get_status()

        if result["status"] == "DIRTY":

            set_ammonia_alert()

        else:

            set_normal()


        print(
            f"MQ137: {result['voltage']:.3f} V | "
            f"Average: {result['average']:.3f} V | "
            f"Baseline: {result['baseline']:.3f} V | "
            f"Change: {result['percent_increase']:.1f}% | "
            f"Threshold: {result['threshold']:.3f} V | "
            f"Status: {result['status']}"
        )

        time.sleep(2)


except KeyboardInterrupt:

    print()
    print("Ammonia monitor test stopped.")


finally:

    led_off()
