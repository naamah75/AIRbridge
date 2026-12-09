# AIRbridge

AIRbridge is a Raspberry Pi appliance for using the ZWO ASIAIR app from a home Wi-Fi network. The Raspberry Pi connects to the home LAN over Ethernet and creates a dedicated Wi-Fi access point. ASIAIR joins that access point in Station Mode. The Pi relays local discovery and the TCP services used by the official app.

The Raspberry Pi serves a status page with service LEDs, clients currently associated with its hotspot, and their IPv4 address and Wi-Fi signal in dBm when available. It looks up manufacturers in a local IEEE database. An administrator can set names for known devices in `/etc/airbridge/client-labels.json` using a JSON object mapping MAC addresses to names. An astrophotography dashboard can run separately, for example in Docker on another machine. The bridge carries the official app's authentication traffic unchanged.

## Requirements

- Raspberry Pi with an Ethernet port and a Wi-Fi adapter that supports access-point mode. Tested on a Raspberry Pi 3 Model B with Raspberry Pi OS Lite, based on Debian 13.
- Raspberry Pi OS with NetworkManager, Python 3.11 or later and systemd. Enable SSH for headless setup and set your WLAN country in Raspberry Pi Imager or with raspi-config.
- A stable IPv4 address for Ethernet, ideally a DHCP reservation. The installer reads that address from eth0. It reserves 192.168.77.10 for ASIAIR on the dedicated 192.168.77.0/24 network. This network needs to be free on the Raspberry Pi.
- The Wi-Fi MAC address of the ASIAIR in Station Mode, available from its current router's client list. Use that address for the DHCP reservation during installation.

## Install

Connect the Pi to the home router by Ethernet. If Git is missing, install it with `sudo apt install git`. Then run the following on the Pi.

~~~sh
git clone https://github.com/naamah75/AIRbridge.git
cd AIRbridge
sudo bash install.sh
~~~

The installer asks for the ASIAIR Wi-Fi MAC address and whether to enable Internet access for Telescope Network. It installs any missing dependencies, creates the 2.4 GHz **AIRbridge** hotspot and enables discovery, TCP relays and the status page at boot. It reuses an AIRbridge Wi-Fi password configured in Raspberry Pi Imager when that profile exists, or generates a password. View it locally on the Pi when connecting the ASIAIR.

~~~sh
sudo nmcli --show-secrets -g 802-11-wireless-security.psk connection show airbridge-hotspot
~~~

1. Open the official app and connect the ASIAIR to **AIRbridge** in Station Mode.
2. Return the phone to the home Wi-Fi and run device discovery in the app.
3. Open the status page at the Raspberry Pi's Ethernet address on port 8080, for example http://192.168.1.80:8080/.

The local bridge uses UDP 4720 for discovery and TCP 4400, 4700, 4800, 4801 and 4900 for the app.

## Updating an existing gateway

Run these commands from a clean checkout to update the gateway software and record its GitHub revision. The hotspot configuration and TCP relays keep running.

~~~sh
git pull --ff-only
sudo apt install iw ieee-data avahi-utils
sudo install -m 0644 airbridge/discovery.py airbridge/status_web.py airbridge/update_check.py airbridge/update_source.py /usr/local/lib/airbridge/
sudo install -d -m 0755 /usr/local/lib/airbridge/status_assets
sudo install -m 0644 airbridge/status_assets/asiair-background.jpg airbridge/status_assets/asiair-favicon.png /usr/local/lib/airbridge/status_assets/
git rev-parse HEAD | sudo tee /usr/local/lib/airbridge/revision >/dev/null
sudo install -m 0644 deploy/airbridge-update-check.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now airbridge-update-check.timer
sudo systemctl start --no-block airbridge-update-check.service
sudo systemctl restart airbridge-status.service airbridge-discovery.service
~~~

The **Aggiornamenti** panel compares the installed AIRbridge commit with GitHub `main` and counts the packages that APT would upgrade. A systemd timer requests a refresh of the APT indexes and runs the checks every six hours. If the refresh fails, the package count uses the indexes already present. The installed commit is available after installing from a clean Git checkout.

To enable installation on demand, run `sudo bash deploy/enable-update-admin.sh` on the Pi. Open **Gestisci aggiornamenti** from the status page, verify the local TLS certificate on first use and log in as `admin`. Retrieve the generated password locally with `sudo cat /etc/airbridge-update-admin/password`. Check the certificate fingerprint separately with `sudo openssl x509 -in /etc/airbridge-update-admin/cert.pem -noout -fingerprint -sha256`.

The AIRbridge job replaces the gateway discovery program, status page, update checker and status assets from the public GitHub commit. Updating the privileged helper, installer, hotspot configuration or systemd units requires a separate installation. The system job runs a standard APT upgrade without removing packages or requesting a reboot. Both jobs run only after an administrator clicks the corresponding button.

## Choosing the hotspot adapter

Open **Impostazioni Wi-Fi** on the status page from the local network. This HTTPS page opens without a sign-in. Choose another adapter by its product name and apply the change. The hotspot keeps its SSID, passphrase and IP address. Clients will briefly disconnect during the change. On an existing gateway with HTTPS administration enabled, install this feature with `sudo bash deploy/enable-wifi-settings.sh`.

## Network diagnostics

The **Rete e sistema** section of the status page shows Raspberry Pi CPU utilization averaged over the last 10 seconds, as well as current used and total RAM. Values refresh every 15 seconds.

Open **Diagnostica di rete** on the status page and select **Avvia test**. The browser measures HTTP round-trip latency and transfers 4 MiB each way to measure download and upload between the browser and the Pi. The Pi pings ASIAIR over its hotspot interface and reports round-trip latency, packet loss and observed Wi-Fi traffic when available. With a repeater, the Wi-Fi traffic sample can include other clients. A separate local comparison estimates the round-trip overhead of the TCP relay on the Pi.

## Opening a hotspot device from the LAN

You can publish the HTTP management page of one hotspot device through a dedicated Ethernet port on the Pi. Associate the device with the AIRbridge hotspot and use its current hotspot IPv4 address, its Wi-Fi MAC address and a free LAN port. This example uses a sample client address and MAC.

~~~sh
sudo bash deploy/enable-client-web-relay.sh 02:00:00:00:00:01 192.168.77.25 8081
~~~

The status page displays **Apri gestione** for the configured device while it is associated. The relay checks the device's MAC address, keeps its original login page and accepts other LAN devices on the dedicated port. The client must keep its configured hotspot IP, or the relay must be configured again with the new IP. Use the optional fourth argument when the device serves HTTP on a port other than 80. For a known client, its assigned name is displayed on its own.

## Linking to AIRcockpit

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
