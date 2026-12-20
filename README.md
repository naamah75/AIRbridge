# AIRbridge

AIRbridge lets the ZWO ASIAIR app find and connect to ASIAIR from your home Wi-Fi. A Linux gateway connects to the home LAN over Ethernet and runs a dedicated Wi-Fi access point. ASIAIR joins that access point in Station Mode. The gateway relays local discovery and the TCP services used by the official app.

The gateway serves a status page with service LEDs, hotspot clients and their IPv4 address and Wi-Fi signal in dBm when available. It looks up manufacturers in a local IEEE database. An administrator can set names for known devices in `/etc/airbridge/client-labels.json` using a JSON object mapping MAC addresses to names. An astrophotography dashboard can run separately, for example in Docker on another machine. The bridge carries the official app's authentication traffic unchanged.

## Requirements

- A Linux host with a wired LAN port and a Wi-Fi adapter supporting access-point mode. The gateway has been hardware-tested on Raspberry Pi OS Lite on a Raspberry Pi 3 Model B.
- systemd (including `systemd-socket-proxyd`), Python 3.11 or later, iproute2 and NetworkManager. NetworkManager must manage the hotspot radio. Configure the WLAN regulatory country for your location.
- A stable IPv4 address on the LAN interface, ideally a DHCP reservation. AIRbridge reserves 192.168.77.10 for ASIAIR on the dedicated 192.168.77.0/24 network. The hotspot network must be free on the host.
- On systems without APT, install dnsmasq and OpenSSL using the distribution's package manager. Internet mode also needs nftables. Install `iw`, iputils ping and `avahi-browse` for Wi-Fi diagnostics and optional AIRcockpit discovery. The operating-system update controls use APT.
- The Wi-Fi MAC address of the ASIAIR in Station Mode, available from its current router's client list. Use that address for the DHCP reservation during installation.

## Install

### Prepare Debian or another Linux host

Connect the host to your home router over Ethernet. On a minimal Debian installation, install the following prerequisites if needed:

~~~sh
sudo apt update
sudo apt install git python3 iproute2 network-manager
~~~

NetworkManager must be running and manage the Wi-Fi adapter you want to use as an access point. Check `systemctl is-active NetworkManager` and `nmcli device status`. If the radio appears as `unmanaged`, check whether another network service is managing that adapter before transferring it to NetworkManager. Ethernet needs an IPv4 address and can keep its existing configuration.

On other Linux distributions, install the same prerequisites with the distribution's package manager. On systems without APT, install the dependencies listed above before running the installer.

### Find and check the interfaces

Download AIRbridge and look up the interface names on your machine:

~~~sh
git clone https://github.com/naamah75/AIRbridge.git
cd AIRbridge
ip -br -4 address
nmcli device status
bash install.sh --check
~~~

The check prints the Ethernet interface and address used by the home LAN and the Wi-Fi interface used by the hotspot. For the LAN, automatic selection prefers a wired interface with a default route. If there are multiple eligible interfaces for either role, supply the names explicitly. For example, a Debian machine that previously reported `Device "eth0" does not exist` might use `enp2s0` for wired LAN and `wlp3s0` for Wi-Fi:

~~~sh
bash install.sh --check --lan enp2s0 --wifi wlp3s0
~~~

Use the names reported by your machine. Some USB Wi-Fi adapters use a name starting with `wlx`. To verify AP support for the example radio, run `nmcli -g WIFI-PROPERTIES.AP device show wlp3s0`. It should report `yes`. The `--check` command requires no root privileges and changes no configuration.

### Install and connect ASIAIR

Use the same interface names you just checked:

~~~sh
sudo bash install.sh --lan enp2s0 --wifi wlp3s0
~~~

If automatic selection chose the correct interfaces, you can run `sudo bash install.sh` without interface arguments. The installer asks for the ASIAIR Wi-Fi MAC address and whether to enable Internet access for Telescope Network. For an unattended installation, pass `--mac AA:BB:CC:DD:EE:FF` using the ASIAIR Station Mode MAC. For optional Internet access add `--internet`. If NetworkManager does not supply a DNS server for the wired LAN, also pass `--dns` with a reachable IPv4 resolver.

The installer creates the 2.4 GHz **AIRbridge** hotspot and enables discovery, TCP relays and the status page at boot. It reuses an AIRbridge Wi-Fi password configured in Raspberry Pi Imager when that profile exists, or generates a password. View it locally when connecting ASIAIR.

~~~sh
sudo nmcli --show-secrets -g 802-11-wireless-security.psk connection show airbridge-hotspot
~~~

1. Open the official app and connect the ASIAIR to **AIRbridge** in Station Mode.
2. Return the phone to the home Wi-Fi and run device discovery in the app.
3. Open the status page using the LAN address printed by the installer, for example http://192.168.1.80:8080/.

The local bridge uses UDP 4720 for discovery and TCP 4400, 4700, 4800, 4801 and 4900 for the app.

### Optional ASCOM Alpaca relay

Some Air models expose an Alpaca server. With a compatible device, enable its LAN relay from the checkout:

~~~sh
sudo bash deploy/enable-alpaca-relay.sh
~~~

The service forwards IPv4 Alpaca discovery on UDP 32227 and exposes the TCP port advertised by the device. Run discovery before connecting to the advertised port. The relay has been tested on loopback.

ZWO documents Alpaca on integrated Air cameras such as the ASI585MC Air and ASI2600 Air. A direct hotspot test with an ASIAIR Mini received no Alpaca discovery response and TCP ports 32323 and 11111 refused connections while the native TCP 4700 service remained reachable. Hardware validation with an Alpaca-compatible Air camera is still pending. The relay requires a native Alpaca server on the connected device. The service indicator shows relay activity.

See the [technical research and hardware findings (Italian)](docs/ALPACA_PROTOCOL.md), [ASCOM API reference](https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html), and [Air-Control](https://github.com/cpius/air-control). The status-page logo comes from the [official ASCOMLibrary repository](https://github.com/ASCOMInitiative/ASCOMLibrary/blob/main/Alpaca.png).

Interface detection was tested with simulated Debian-style names, and `--check` was run on Raspberry Pi OS with its existing adapters. A complete installation on a separate Debian machine is still pending.

## Updating an existing gateway

Run these commands from a clean checkout to update the gateway software and record its GitHub revision. The hotspot configuration and TCP relays keep running.

~~~sh
git pull --ff-only
sudo apt install iw ieee-data avahi-utils
sudo install -m 0644 airbridge/discovery.py airbridge/status_web.py airbridge/update_check.py airbridge/update_source.py airbridge/wifi_config.py airbridge/web_locale.py /usr/local/lib/airbridge/
sudo install -d -m 0755 /usr/local/lib/airbridge/status_assets
sudo install -m 0644 airbridge/status_assets/asiair-background.jpg airbridge/status_assets/asiair-favicon.png airbridge/status_assets/alpaca-logo.png /usr/local/lib/airbridge/status_assets/
git rev-parse HEAD | sudo tee /usr/local/lib/airbridge/revision >/dev/null
sudo install -m 0644 deploy/airbridge-update-check.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now airbridge-update-check.timer
sudo systemctl start --no-block airbridge-update-check.service
sudo systemctl restart airbridge-status.service airbridge-discovery.service
~~~

The **Updates** panel compares the installed AIRbridge commit with GitHub `main` and counts the packages that APT would upgrade. A systemd timer requests a refresh of the APT indexes and runs the checks every six hours. If the refresh fails, the package count uses the indexes already present. The installed commit is available after installing from a clean Git checkout.

To enable installation on demand, or to upgrade the HTTPS settings and update pages on an existing gateway, run `sudo bash deploy/enable-update-admin.sh` from the updated checkout. Open **Manage updates** from the status page, verify the local TLS certificate on first use and log in as `admin`. Retrieve the password locally with `sudo cat /etc/airbridge-update-admin/password`. Check the certificate fingerprint separately with `sudo openssl x509 -in /etc/airbridge-update-admin/cert.pem -noout -fingerprint -sha256`.

The AIRbridge job replaces the gateway discovery program, status page, update checker, language catalog and status assets from the public GitHub commit. Updating the HTTPS administration service, privileged helper, installer, hotspot configuration or systemd units requires a separate installation. The system job runs a standard APT upgrade without removing packages or requesting a reboot. Both jobs run only after an administrator clicks the corresponding button.

## Choosing the hotspot adapter

From the local network, open **Settings → Wi-Fi hotspot → Wi-Fi settings**. This HTTPS page opens without a sign-in. Choose another adapter by its product name and apply the change. The hotspot keeps its SSID, passphrase and IP address. Clients will briefly disconnect during the change. On an existing gateway with HTTPS administration enabled, install this feature with `sudo bash deploy/enable-wifi-settings.sh`.

## Network diagnostics

The gateway status, diagnostics, Wi-Fi settings and update pages are available in English and Italian. AIRbridge uses your browser language on the first visit, with English as the fallback. Open **Settings → Interface language** and select **English** or **Italiano** to save your preference.

The **Network and system** section of the status page shows Raspberry Pi CPU utilization averaged over the last 10 seconds, as well as current used and total RAM. Values refresh every 15 seconds.

Open **Network diagnostics** on the status page and select **Run test**. The browser measures HTTP round-trip latency and transfers 4 MiB each way to measure download and upload between the browser and the Pi. The Pi pings ASIAIR over its hotspot interface and reports round-trip latency, packet loss and observed Wi-Fi traffic when available. With a repeater, the Wi-Fi traffic sample can include other clients. A separate local comparison estimates the round-trip overhead of the TCP relay on the Pi.

## Opening a hotspot device from the LAN

You can publish the HTTP management page of one hotspot device through a dedicated Ethernet port on the Pi. Associate the device with the AIRbridge hotspot and use its current hotspot IPv4 address, its Wi-Fi MAC address and a free LAN port. This example uses a sample client address and MAC.

~~~sh
sudo bash deploy/enable-client-web-relay.sh 02:00:00:00:00:01 192.168.77.25 8081
~~~

The status page displays **Apri gestione** for the configured device while it is associated. The relay checks the device's MAC address, keeps its original login page and accepts other LAN devices on the dedicated port. The client must keep its configured hotspot IP, or the relay must be configured again with the new IP. Use the optional fourth argument when the device serves HTTP on a port other than 80. For a known client, its assigned name is displayed on its own.

## Linking to AIRcockpit

See the [AIRcockpit installation guide](https://github.com/naamah75/AIRcockpit#readme) for the dashboard, Docker Compose setup and optional passive telemetry service.

The status page shows an **Apri AIRcockpit** button when a dashboard is configured or discovered. To pin a dashboard, write its HTTP or HTTPS URL on a single line in `/etc/airbridge/aircockpit-url` on the Raspberry Pi. This takes precedence over discovery.

For automatic discovery, advertise an `_aircockpit._tcp` service over mDNS from the dashboard's LAN host. The announcement must contain the port published by Docker on that host and point to its LAN address. On an Avahi host, this can be done without changing the container by installing an `aircockpit.service` file in `/etc/avahi/services/`. This example advertises a dashboard published on port 3002.

~~~xml
<?xml version="1.0" standalone="no"?>
<!DOCTYPE service-group SYSTEM "avahi-service.dtd">
<service-group>
  <name replace-wildcards="yes">AIRcockpit on %h</name>
  <service protocol="ipv4">
    <type>_aircockpit._tcp</type>
    <port>3002</port>
  </service>
</service-group>
~~~

### When readings refresh in AIRcockpit

With passive telemetry enabled, the Raspberry Pi can read selected measurements from ASIAIR replies passing through the gateway. The official app requests different measurements depending on the screen in use. The green connection indicator in AIRcockpit shows that the controller is responding. Check the age badge on each value to see when that measurement last arrived.

We tested an ASIAIR Mini running firmware 3.1 (15.71) in Station Mode through AIRbridge with the ZWO app on an Android tablet.

| Tablet screen | What AIRcockpit received |
| --- | --- |
| App in the background | No new voltage or current samples for two minutes. Two cooler power events still arrived. |
| App back in the foreground on another screen | Camera, focuser, storage and dithering settings refreshed. Two electrical readings arrived, then stopped. |
| Power panel showing volts and amps | The gateway observed 51 distinct electrical samples in 52 seconds. The focuser reading kept its earlier timestamp. |

For continuous voltage and current readings on this setup, keep the Power panel visible. AIRcockpit polls the gateway every two seconds and estimates watts from voltage × current. The event log groups repeated values. Individual readings may refresh at different rates on other app versions and devices.

This observation was read-only. The separate AIRcockpit connection still received an authentication challenge while the tablet was connected.

## Optional Internet access for Telescope Network

Local mode is the default on a fresh install. You can opt in to Internet access during setup or enable it later on your dedicated Raspberry Pi.

~~~sh
sudo bash install.sh --internet
~~~

This mode gives the ASIAIR DHCP lease a gateway and DNS resolver. It limits forwarded traffic from the hotspot to the ASIAIR's reserved address and blocks new forwarded connections toward the hotspot. Disconnect and reconnect the ASIAIR to AIRbridge so it requests a fresh DHCP lease. A lease issued before this mode was enabled still has the previous network settings. Run the account binding or rebind in the official ZWO app. [ZWO Telescope Network guide](https://us.zwoastro.com/blogs/usage-tutorials/asiair-new-features-and-user-guide)

To return to local mode, disable and stop airbridge-internet.service, remove /etc/airbridge/dhcp.d/internet.conf, restart airbridge-dhcp.service and reconnect the ASIAIR.

## Verification

~~~sh
python3 -m unittest discover -s tests -v
~~~

Local discovery and opening the device in the official app were verified on firmware 3.1 (15.71). Check the [release notes](#release-notes) for the status of the Telescope Network test.

## Release notes

- Local discovery, TCP forwarding, the Raspberry Pi status page and a guided installer.
- The status page shows service LEDs, associated Wi-Fi clients, local manufacturer lookup, and per-client RX/TX counters, link rates and signal bars when reported by the driver.
- The status page serves its ASIAIR-themed header image and favicon locally.
- Optional per-client HTTP relays link to the device management page from the LAN. Verified with the TP-Link RE330.
- Telescope Network rebind worked in the official ZWO app on the tested setup after the ASIAIR received updated DHCP settings.

## License

The ASIAIR branding and product imagery depict ZWO's ASIAIR. AIRbridge is an independent project.

MIT. This is an independent project for use with ZWO ASIAIR hardware.
