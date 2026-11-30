# AIRbridge

AIRbridge is a Raspberry Pi appliance for using the ZWO ASIAIR app from a home Wi-Fi network. The Raspberry Pi connects to the home LAN over Ethernet and creates a dedicated Wi-Fi access point. ASIAIR joins that access point in Station Mode. The Pi relays local discovery and the TCP services used by the official app.

The Raspberry Pi serves a small status page. An astrophotography dashboard can run separately, for example in Docker on another machine. The bridge carries the official app's authentication traffic unchanged.

## Requirements

- Raspberry Pi with an Ethernet port and a Wi-Fi adapter that supports access-point mode. Tested on a Raspberry Pi 3 Model B with Raspberry Pi OS Lite, based on Debian 13.
- Raspberry Pi OS with NetworkManager, Python 3.11 or later, systemd, OpenSSL, dnsmasq and SSH for headless setup.
- A stable IPv4 address for Ethernet, ideally a DHCP reservation. The installer reads that address from eth0. It reserves 192.168.77.10 for ASIAIR on the dedicated 192.168.77.0/24 network. This network needs to be free on the Raspberry Pi.
- The Wi-Fi MAC address of the ASIAIR in Station Mode, available from its current router's client list. Use that address for the DHCP reservation during installation.

## Install

Connect the Pi to the home router by Ethernet. Run the following on the Pi from an administrator account.

~~~sh
sudo apt update
sudo apt install git dnsmasq-base openssl
git clone https://github.com/naamah75/AIRbridge.git
cd AIRbridge
sudo bash deploy/raspberry-pi.sh AA:BB:CC:DD:EE:FF
sudo bash deploy/install-services.sh
~~~

Replace the example MAC address with the ASIAIR Wi-Fi MAC. The installer creates the 2.4 GHz **AIRbridge** hotspot. It reuses an AIRbridge Wi-Fi password configured in Raspberry Pi Imager when that profile exists, or generates a password. View it locally on the Pi when connecting the ASIAIR.

~~~sh
sudo nmcli --show-secrets -g 802-11-wireless-security.psk connection show airbridge-hotspot
~~~

1. Open the official app and connect the ASIAIR to **AIRbridge** in Station Mode.
2. Return the phone to the home Wi-Fi and run device discovery in the app.
3. Open the status page at the Raspberry Pi's Ethernet address on port 8080, for example http://192.168.1.80:8080/.

The local bridge uses UDP 4720 for discovery and TCP 4400, 4700, 4800, 4801 and 4900 for the app.

## Optional Internet access for Telescope Network

Local mode is the default. To provide Internet access for Telescope Network, use a dedicated Raspberry Pi and enable the optional forwarding and NAT service.

~~~sh
sudo apt install nftables
sudo bash deploy/install-services.sh --internet
~~~

This mode gives the ASIAIR DHCP lease a gateway and DNS resolver. It limits forwarded traffic from the hotspot to the ASIAIR's reserved address and blocks new forwarded connections toward the hotspot. Disconnect and reconnect the ASIAIR to AIRbridge so it requests a fresh DHCP lease. A lease issued before this mode was enabled still has the previous network settings. Run the account binding or rebind in the official ZWO app. [ZWO Telescope Network guide](https://us.zwoastro.com/blogs/usage-tutorials/asiair-new-features-and-user-guide)

To return to local mode, disable and stop airbridge-internet.service, remove /etc/airbridge/dhcp.d/internet.conf, restart airbridge-dhcp.service and reconnect the ASIAIR.

## Verification

~~~sh
python3 -m unittest discover -s tests -v
~~~

Local discovery and opening the device in the official app were verified on firmware 3.1 (15.71). Check the [release notes](#release-notes) for the status of the Telescope Network test.

## Release notes

- Initial release with local discovery, TCP forwarding and the Raspberry Pi status page.
- Telescope Network egress is optional. A DHCP capture confirmed gateway and DNS after reconnecting, and the test Raspberry Pi forwarded Internet traffic in both directions. The account rebind has yet to be verified end to end. Complete it in the official app.

## License

MIT. This is an independent project for use with ZWO ASIAIR hardware.
