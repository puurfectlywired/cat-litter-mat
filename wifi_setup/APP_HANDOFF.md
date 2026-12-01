# PUUR App: Wi-Fi Setup handoff

The Raspberry Pi side is separate from Flutter and Firebase. No app files, Firestore documents, or user logic are changed.

## Add to Settings

- New item: **Mat Wi-Fi Setup**
- Text: "To connect your litter mat, open your phone's Wi-Fi settings and join **PUUR-Mat-Setup** using the setup password provided with the mat. Your phone may say 'No Internet'; stay connected. Return here and tap **Open Wi-Fi Setup**."
- **Open Wi-Fi Setup** opens the device browser at `http://10.42.0.1:8080/` (not HTTPS).
- The phone must first be connected to the mat's hotspot. This URL will not work over cellular or an unrelated Wi-Fi network.
- If the hotspot is not visible, the mat may already be online; a future Wi-Fi reset/reconfiguration action can start the setup hotspot (not implemented in Flutter).
- After the Wi-Fi connection succeeds, the phone is disconnected from the temporary hotspot. The existing Firestore data and app features should resume when the Pi has Internet.

## Pi API (optional for future native Flutter screen)

- `GET http://10.42.0.1:8080/api/networks` -> `{ "networks": ["..."] }` (best effort, may be empty while hotspot is active)
- `GET http://10.42.0.1:8080/api/status` -> `{"phase":"ready|connecting|failed|connected", "message":"...", "network":"...", "hotspot_active":true|false}`
- `POST http://10.42.0.1:8080/api/connect` with JSON `{"ssid":"Home SSID", "password":"WPA password"}` -> HTTP 202 accepted

The first version should use the external browser (simpler than embedding a WebView). If implementing native API calls later, Android may need cleartext HTTP and local-network permissions/configuration depending on SDK and target platform. Do not send the password through Firebase.

## Notes / limitations

- Prototype only: user account remains configured on the Pi (`ACTIVE_USER_UID`). Device claiming/ownership transfer is outside scope.
- One built-in Pi Wi-Fi interface: AP and client network are not simultaneous. The browser connection is expected to drop when provisioning starts.
- Local HTTP + WPA2 hotspot; use a unique strong hotspot password before user demos or deployment.
- This initial version supports WPA/WPA2 Personal networks with a passphrase, not enterprise login portals, open networks, WEP or 802.1X.
- If the hotspot stays unavailable after failed setup, use the attached Raspberry Pi monitor and keyboard to inspect logs and reactivate the Hotspot profile.
