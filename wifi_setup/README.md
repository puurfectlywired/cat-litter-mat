# PUUR Raspberry Pi Wi-Fi setup (capstone prototype)

This is separate from `main.py`, Flutter PUUR, BLE, cat identification and Firebase. It expects NetworkManager 1.52.1 or compatible, interface `wlan0`, a previously created NetworkManager connection named `Hotspot` broadcasting `PUUR-Mat-Setup`, and hotspot IP `10.42.0.1`.

## Before beginning

Have a physical monitor and keyboard connected (as for the first test), so Wi-Fi changes won't lock you out. Stop the old `python3 -m http.server 8080` using Ctrl+C. Keep your existing `LAN of the cats` saved Wi-Fi profile.

## Install project files

Copy `index.html` and `server.py` to `~/cat-litter-mat/wifi_setup/`. Keep `README.md` and `APP_HANDOFF.md` there too if desired.

```bash
cd ~/cat-litter-mat
python3 -m py_compile wifi_setup/server.py
sudo nmcli connection modify "Hotspot" connection.autoconnect no
sudo nmcli connection up "Hotspot"
sudo python3 wifi_setup/server.py
```

Connect phone to `PUUR-Mat-Setup`, open `http://10.42.0.1:8080` and test. The service writes home credentials to a root-only NetworkManager profile, never to this repository. A successful connection turns off the hotspot. To test again, stop the foreground server with Ctrl+C, reactivate Hotspot, restart server, and join hotspot on your phone.

The hotspot may not provide reliable network scanning while it is active. Users can always type the SSID manually.

## Confirm successful home connection

```bash
nmcli device status
nmcli -g GENERAL.CONNECTION device show wlan0
```

To restore home connection manually:

```bash
sudo nmcli connection up "LAN of the cats"
```

To restore the hotspot manually:

```bash
sudo nmcli connection up "Hotspot"
```

## Enable start-on-boot only after a successful manual test

```bash
sudo cp ~/cat-litter-mat/wifi_setup/puur-wifi-setup.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now puur-wifi-setup.service
systemctl status puur-wifi-setup.service --no-pager
```

Once enabled, the service starts with the Pi. It lets NetworkManager try saved home Wi-Fi for 35 seconds before activating the hotspot if no connection is active. After a network failure it retries hotspot recovery. It does **not** automatically start or modify `main.py`; that should have its own service later.

Check logs:

```bash
sudo journalctl -u puur-wifi-setup.service -n 40 --no-pager
```

Turn off autostart and stop the service:

```bash
sudo systemctl disable --now puur-wifi-setup.service
```

## Security scope

- The Python web process runs as root in this prototype to manage system network connections. Its endpoints accept only the setup hotspot subnet, plus localhost; it is not intended as an Internet-facing service. The systemd unit applies basic filesystem restrictions. A production design would separate the unprivileged web server from a restricted privileged helper.
- Setup is HTTP over a password-protected private hotspot. Do not reuse a public demonstration hotspot password. Rotate to a strong unique password.
- The home Wi-Fi passphrase is stored in `/etc/NetworkManager/system-connections` with root-only file permissions and does not appear in project files or subprocess arguments.
- This supports only WPA/WPA2 personal passphrase home networks. Do not commit NetworkManager profiles to GitHub.
- If a WPA3-only home network or unusual Wi-Fi name/password fails, inspect NM logs and modify the networking profile as needed.

## Test checklist

- [ ] Pi hotspot visible, phone can open webpage
- [ ] Network list appears or manual SSID input available
- [ ] Wrong password fails and returns Pi to `PUUR-Mat-Setup`
- [ ] Correct home Wi-Fi connects and hotspot disappears
- [ ] `nmcli device status` shows home Wi-Fi
- [ ] Pi retains correct home Wi-Fi after reboot
- [ ] At boot, hotspot activates if no saved home Wi-Fi is available
- [ ] Future Flutter Settings item opens `http://10.42.0.1:8080`
