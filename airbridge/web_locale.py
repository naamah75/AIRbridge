"""English and Italian labels for the AIRbridge gateway."""

import re
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs


EN = {
    "Aggiornamenti": "Updates",
    "Aggiornamenti AIRbridge": "AIRbridge updates",
    "Aggiornato alle": "Updated at",
    "Aggiornato · {revision}": "Up to date · {revision}",
    "Aggiornamento disponibile · {installed} → {latest}": "Update available · {installed} → {latest}",
    "Versione locale · base GitHub {revision}": "Local build · GitHub base {revision}",
    "GitHub ora a {revision}": "GitHub is now at {revision}",
    "GitHub {revision} · versione installata non registrata": "GitHub {revision} · installed version unrecorded",
    "Controllo GitHub non disponibile": "GitHub check unavailable",
    "controllo GitHub non disponibile": "GitHub check unavailable",
    "In attesa del primo controllo": "Waiting for the first check",
    "Controllo APT non disponibile": "APT check unavailable",
    "Nessun pacchetto aggiornabile": "No package updates available",
    "1 pacchetto aggiornabile": "1 package update available",
    "{count} pacchetti aggiornabili": "{count} package updates available",
    "Sistema operativo": "Operating system",
    "Ultimo controllo": "Last checked",
    "Gestisci aggiornamenti": "Manage updates",
    "Aggiorna AIRbridge": "Update AIRbridge",
    "Aggiorna il sistema": "Update the operating system",
    "Richiesta inviata. Ricarica la pagina per verificarne l’esito.": "Request submitted. Reload this page to check the result.",
    "Nessun aggiornamento disponibile per l’installazione.": "No updates available to install.",
    "Aggiornamento in corso…": "Update in progress…",
    "AIRbridge è già aggiornato.": "AIRbridge is already up to date.",
    "Aggiornamento non completato. Verifica il registro del servizio.": "Update failed. Check the service log.",
    "Aggiornamento del sistema completato.": "Operating system update completed.",
    "Aggiornamento del sistema completato. È richiesto un riavvio.": "Operating system update completed. A restart is required.",
    "Stato dei servizi": "Service status",
    "Rete e sistema": "Network and system",
    "Dispositivi connessi all’hotspot": "Devices connected to the hotspot",
    "Stato delle associazioni non disponibile.": "Connected device list unavailable.",
    "Nessun dispositivo associato.": "No devices connected.",
    "Apri AIRcockpit": "Open AIRcockpit",
    "Apri gestione": "Open device settings",
    "Stato di rete ASIAIR": "ASIAIR network status",
    "Accesso Internet ASIAIR": "ASIAIR Internet access",
    "Indirizzo ASIAIR": "ASIAIR address",
    "Radio hotspot": "Hotspot adapter",
    "Hotspot AIRbridge": "AIRbridge hotspot",
    "Relay TCP": "TCP relay",
    "Relay Alpaca": "Alpaca relay",
    "Specifiche ufficiali Alpaca": "Official Alpaca specification",
    "Attivo": "Active",
    "Disattivato": "Inactive",
    "Errore": "Failed",
    "Avvio": "Starting",
    "Raggiunto via ARP": "Reached via ARP",
    "Ultimo contatto in cache": "Last contact cached",
    "Non raggiunto via ARP": "Unreachable via ARP",
    "Verifica in corso": "Checking",
    "Nessun contatto recente": "No recent contact",
    "Stato non disponibile": "Status unavailable",
    "IP non rilevato": "IP address undetected",
    "Dispositivo Wi-Fi": "Wi-Fi device",
    "Adattatore USB": "USB adapter",
    "Wi-Fi integrato": "Built-in Wi-Fi",
    "Raspberry acceso da": "Raspberry uptime",
    "Memoria RAM": "RAM",
    "CPU · media 10 s": "CPU · 10 s average",
    "Non disponibile": "Unavailable",
    "Ricezione del Raspberry": "Raspberry receive",
    "Trasmissione del Raspberry": "Raspberry transmit",
    "pacchetti": "packets",
    "Statistiche Wi-Fi": "Wi-Fi statistics",
    "Traffico totale": "Total traffic",
    "Velocità link": "Link rate",
    "Impostazioni Wi-Fi": "Wi-Fi settings",
    "Sposta hotspot su": "Move hotspot to",
    "Scegli un adattatore": "Choose an adapter",
    "Applica": "Apply",
    "Il cambio scollega per qualche istante i dispositivi sull’hotspot.": "Switching briefly disconnects devices from the hotspot.",
    "Nessun altro adattatore disponibile.": "No other adapters available.",
    "Radio configurata": "Configured adapter",
    "Adattatore aggiornato.": "Hotspot adapter changed.",
    "Questo adattatore è già configurato.": "This adapter is already configured.",
    "Torna alla pagina di stato": "Back to the status page",
    "Cambio non riuscito.": "Could not switch adapters.",
    "L’adattatore selezionato non è disponibile in modalità hotspot.": "The selected adapter is unavailable in access point mode.",
    "Il profilo hotspot esistente non ha un’interfaccia valida.": "The existing hotspot profile has no valid interface.",
    "L’adattatore selezionato è in uso da un’altra connessione.": "Another connection is using the selected adapter.",
    "Configurazione DHCP dell’hotspot non riconosciuta.": "The hotspot DHCP configuration was not recognized.",
    "Configurazione Internet dell’hotspot non riconosciuta.": "The hotspot Internet configuration was not recognized.",
    "Configurazione Internet dell’hotspot mancante.": "The hotspot Internet configuration is missing.",
    "Ripristino incompleto. Controlla l’hotspot dalla LAN.": "Rollback incomplete. Check the hotspot from the LAN.",
    "Cambio non riuscito. L’hotspot è tornato alla radio precedente.": "Switch failed. The hotspot returned to its previous adapter.",
    "Un cambio di adattatore è già in corso.": "An adapter switch is already in progress.",
    "Impossibile leggere la configurazione dell’hotspot.": "Could not read the hotspot configuration.",
    "Apri diagnostica": "Open diagnostics",
    "Lingua": "Language",
    "Impostazioni": "Settings",
    "Lingua dell’interfaccia": "Interface language",
    "La scelta viene salvata in questo browser.": "Your choice is saved in this browser.",
    "Hotspot Wi-Fi": "Wi-Fi hotspot",
    "Adattatore in uso": "Current adapter",
    "Gestione della radio dal browser non attiva.": "Browser controls for the hotspot adapter are disabled.",
    "La gestione degli aggiornamenti richiede l’accesso amministrativo.": "Managing updates requires administrator access.",
    "Gestione degli aggiornamenti dal browser non attiva.": "Browser controls for updates are disabled.",
}

DIAGNOSTICS_EN = {
    "Diagnostica di rete": "Network diagnostics",
    "Torna ad AIRbridge": "Back to AIRbridge",
    "Il test LAN trasferisce 4 MiB per direzione. La verifica verso l’ASIAIR usa solo ping.": "The LAN test transfers 4 MiB in each direction. The ASIAIR connectivity check uses ping.",
    "Avvia test": "Run test",
    "Latenza HTTP mediana": "Median HTTP latency",
    "Download verso il browser": "Download to the browser",
    "Upload verso il Raspberry": "Upload to the Raspberry Pi",
    "Latenza mediana / massima": "Median / maximum latency",
    "Perdita di pacchetti": "Packet loss",
    "Traffico Wi-Fi RX / TX dal Raspberry": "Raspberry Pi Wi-Fi RX / TX traffic",
    "Traffico effettivo in 2 secondi, senza generare trasferimenti. Se l’ASIAIR passa da un ripetitore, il valore può includere altri client del ripetitore.": "Traffic observed over two seconds. If ASIAIR connects through a repeater, the reading may include its other clients.",
    "Ritardo del relay TCP": "TCP relay delay",
    "Incremento RTT stimato": "Estimated added RTT",
    "Confronto sul Raspberry con e senza il relay TCP usato da AIRbridge. La misura in loopback esclude rete LAN, Wi-Fi e tempi di risposta dell’ASIAIR.": "Compares Raspberry Pi loopback times with and without the AIRbridge TCP relay. The LAN, Wi-Fi and ASIAIR response time are outside this measurement.",
    "Misuro la connessione LAN…": "Testing the LAN connection…",
    "Misuro il percorso verso ASIAIR e il relay…": "Testing the path to ASIAIR and the relay…",
    "Nessuna risposta": "No response",
    "Misura non disponibile": "Measurement unavailable",
    "Alcune misure non sono riuscite. Puoi ripetere il test.": "Some measurements failed. You can run the test again.",
    "Test completato.": "Test complete.",
}
EN.update(DIAGNOSTICS_EN)
DIAGNOSTIC_TEXT = re.compile("|".join(map(re.escape, DIAGNOSTICS_EN)))


def translate(text: str, language: str) -> str:
    if language == "it":
        return text
    revision = re.fullmatch(r"AIRbridge aggiornato a ([a-f0-9]{7})\.", text)
    if revision:
        return f"AIRbridge updated to {revision[1]}."
    for label in ("Adattatore USB", "Wi-Fi integrato", "Dispositivo Wi-Fi"):
        if text.startswith(label + " · ") or text.startswith(label + " …"):
            return EN[label] + text[len(label):]
    return EN.get(text, text)


def language_for(headers, path: str) -> tuple[str, str | None]:
    explicit = parse_qs(path.partition("?")[2]).get("lang", [])
    if len(explicit) == 1 and explicit[0] in {"it", "en"}:
        language = explicit[0]
        return language, f"airbridge_lang={language}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly"
    try:
        cookie = SimpleCookie(headers.get("Cookie", "")).get("airbridge_lang")
    except CookieError:
        cookie = None
    if cookie and cookie.value in {"it", "en"}:
        return cookie.value, None
    preferences = []
    for item in headers.get("Accept-Language", "").split(","):
        tag, _, parameter = item.partition(";")
        language = tag.strip().lower().split("-")[0]
        weight = parameter.strip().removeprefix("q=")
        try:
            quality = float(weight) if weight else 1.0
        except ValueError:
            continue
        if language in {"it", "en"} and 0 < quality <= 1:
            preferences.append((quality, language))
    return (max(preferences, key=lambda entry: entry[0])[1] if preferences else "en"), None


def language_links(path: str, language: str) -> str:
    english = ' aria-current="true"' if language == "en" else ""
    italian = ' aria-current="true"' if language == "it" else ""
    return (
        f'<nav class="language" aria-label="{translate("Lingua", language)}">'
        f'<a href="{path}?lang=en" lang="en"{english}>English</a> · '
        f'<a href="{path}?lang=it" lang="it"{italian}>Italiano</a></nav>'
    )


def translate_diagnostics(page: str, language: str) -> str:
    if language == "en":
        page = DIAGNOSTIC_TEXT.sub(lambda match: DIAGNOSTICS_EN[match[0]], page)
    return page.replace('<html lang="it">', f'<html lang="{language}">')
