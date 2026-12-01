#!/bin/bash

cd /home/catslife/cat-litter-mat || exit 1

# Wait for internet before starting the litter mat.
while [ "$(/usr/bin/nmcli networking connectivity)" != "full" ]; do
    echo "Waiting for home Wi-Fi connection..."
    sleep 10
done

echo "Internet connected. Starting PUUR litter mat."

exec /home/catslife/yolo-cat-env/bin/python3 main.py
