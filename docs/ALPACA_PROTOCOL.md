# ASCOM Alpaca e ASIAIR

## Compatibilità ZWO

Ricerca documentale svolta il 19 dicembre 2026. La specifica ASCOM definisce il protocollo, mentre il produttore decide quali dispositivi e interfacce esporre. La presenza di un controller ASIAIR incorporato in una camera Air non determina le funzionalità dei controller ASIAIR separati.

| Dispositivo | Evidenza disponibile | Interfacce Alpaca accertate |
| --- | --- | --- |
| ASI585MC Air | Manuale ZWO e implementazione indipendente Air-Control | Camera principale e camera guida. Air-Control usa TCP 32323 |
| ASI2600MC Air e ASI2600MM Air | Documentazione della famiglia ASI2600 Air e dichiarazioni ZWO | Camera principale e camera guida |
| ASIAIR Mini | Risposta pubblica del personale ZWO sui controller separati, prove AIRbridge senza annunci | Nessuna interfaccia Alpaca confermata |
| ASIAIR Plus, Pro e altre generazioni del controller separato | Risposta pubblica ZWO sui controller separati | Nessuna interfaccia Alpaca confermata |

ZWO ha indicato sul suo forum che, al momento della risposta, non prevedeva il supporto Alpaca per il controller ASIAIR separato. Le note pubbliche della versione ASIAIR 3.1 del novembre 2026 non annunciano tale supporto. Per le camere Air, ZWO descrive invece l'integrazione con applicazioni astronomiche di terzi attraverso Alpaca. L'esposizione delle singole periferiche esterne collegate alle camere rimane da accertare.

Fonti primarie: [risposta del personale ZWO](https://bbs.zwoastro.com/d/25729/18), [dettagli sulle periferiche](https://bbs.zwoastro.com/d/25729/20), [ASIAIR 3.1](https://bbs.zwoastro.com/d/27497-asiair-v31-has-been-released/33), [ASI2600MC Air](https://www.zwoastro.com/product/zwo-asi2600mc-air/), [manuale ASI2600 Air](https://i.zwoastro.com/wp-content/uploads/2025/06/fc9b30ae6ea0aa4b331322439dee063c.pdf#page=91), [manuale ASI585MC Air](https://i.zwoastro.com/wp-content/uploads/2025/05/4823be3cbf3d4074558bda927ebbd258.pdf#page=83).

### Air-Control

Il repository dichiara un ambito ampio per la famiglia ASIAIR. I moduli che implementano e cercano Alpaca identificano esplicitamente la ASI585MC Air e la porta 32323. Lo stesso repository descrive anche le RPC proprietarie ZWO, con evidenze sul firmware 43.97 della ASI585MC Air. Queste differenze sono importanti nell'attribuire la compatibilità a uno specifico modello.

Fonti del codice: [README](https://github.com/cpius/air-control), [ricerca dei dispositivi](https://github.com/cpius/air-control/blob/main/rig/discover.py), [client Alpaca](https://github.com/cpius/air-control/blob/main/lib/alpaca.py), [inventario RPC](https://github.com/cpius/air-control/blob/main/docs/RPC_METHODS.md).

## Specifiche normative

- [ASCOM Alpaca API Reference v12, febbraio 2026](https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html) — trasporto, gestione, discovery, errori e immagini.
- [Documentazione ASCOM](https://ascom-standards.org/Documentation/Index.htm) — indice ufficiale delle pubblicazioni.
- [OpenAPI / Swagger](https://www.ascom-standards.org/api/) — catalogo delle operazioni HTTP, parametri, tipi, risposte e schemi della API Device e Management.
- [ASCOM Master Interfaces](https://ascom-standards.org/newdocs/index.html) — semantica, unità, stati, vincoli e versione delle singole proprietà e operazioni.
- [Alpyca](https://ascom-standards.org/alpyca/) — client Python ufficiale con riferimento delle interfacce.

La versione del documento di specifica, la versione dell'API nel percorso HTTP e la versione dell'interfaccia di un singolo dispositivo sono indipendenti. La API corrente usa il percorso `v1`.

## Trasporto e porte

| Servizio | Trasporto | Porta |
| --- | --- | --- |
| Discovery Alpaca | UDP | 32227 predefinita e configurabile |
| API e gestione Alpaca | HTTP/HTTPS su TCP | Annunciata dal server nel discovery |
| ASCOM Remote | TCP | 11111 è il valore convenzionale, configurabile |
| ZWO Air osservata in Air-Control | TCP | 32323 sulla ASI585MC Air |
| Discovery proprietario ASIAIR | UDP | 4720 |
| Canali proprietari ASIAIR usati da AIRbridge | TCP | 4400, 4700, 4800, 4801, 4900 |
| Archivio immagini SMB | TCP | 445 |

Il relay per il canale guida 4500 è opzionale nelle configurazioni AIRbridge che consentono l'anteprima guida. I servizi proprietari mantengono le proprie regole e autenticazione.

Fonti: [specifica Alpaca](https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html), [configurazione ASCOM Remote](https://download.ascom-standards.org/docs/RemoteInstConf.pdf), [guida AIRbridge](../README.md).

### Discovery IPv4 e IPv6

Il client invia il datagramma ASCII di 16 byte `alpacadiscovery1` alla porta UDP 32227. In IPv4 può usare il broadcast della sottorete. Il server risponde in unicast al mittente con un oggetto JSON contenente la porta TCP effettiva.

```json
{"AlpacaPort": 32323}
```

L'indirizzo IP del servizio è quello del mittente della risposta UDP. Il client può quindi interrogare il server senza un indirizzo configurato manualmente. Il discovery IPv6 opzionale usa il gruppo multicast link-local `ff12::a1:9aca`. La specifica disciplina anche il riutilizzo della porta UDP per più server sullo stesso host (opzioni socket appropriate alla piattaforma). Air-Control cerca inoltre via mDNS `_alpaca._tcp`, come metodo aggiuntivo.

Fonte: [API Reference, sezioni sul discovery](https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html).

### Management API e configurazione

| HTTP | Percorso | Risultato |
| --- | --- | --- |
| GET | `/management/apiversions` | Versioni API supportate, normalmente `[1]` |
| GET | `/management/v1/description` | Nome server, produttore, versione e ubicazione |
| GET | `/management/v1/configureddevices` | Dispositivi pubblicati dal server |
| GET | `/setup` | Eventuale pagina HTML di configurazione server |
| GET | `/setup/v1/{device_type}/{device_number}/setup` | Eventuale pagina HTML del dispositivo |

L'elenco dei dispositivi include `DeviceName`, `DeviceType`, `DeviceNumber` e `UniqueID`. Il numero identifica un dispositivo nel server per una determinata classe. L'identificatore univoco deve consentire al client di riconoscere lo stesso dispositivo anche quando cambia indirizzo o dopo un riavvio.

### Device API

Percorso generale `/api/v1/{device_type}/{device_number}/{command}` con nomi del percorso in minuscolo. Le letture usano `GET` con parametri nella query. Le operazioni usano `PUT` e parametri nel corpo `application/x-www-form-urlencoded`. Usare i nomi e tipi definiti da OpenAPI, inclusa la grafia delle chiavi JSON.

Esempi di lettura generici, da eseguire su un server compatibile e connesso secondo la propria interfaccia:

```http
GET /management/v1/configureddevices HTTP/1.1
GET /api/v1/camera/0/interfaceversion HTTP/1.1
GET /api/v1/camera/0/connected?ClientID=1&ClientTransactionID=12 HTTP/1.1
GET /api/v1/telescope/0/rightascension HTTP/1.1
```

Le transazioni del client possono includere `ClientID` e `ClientTransactionID`, interi senza segno a 32 bit. Il secondo permette di correlare la richiesta alla risposta. Il server restituisce l'identificatore ricevuto (o zero in sua assenza) e il suo `ServerTransactionID`.

Esempio sintetico di risposta a una lettura:

```json
{
  "ClientTransactionID": 12,
  "ServerTransactionID": 42,
  "ErrorNumber": 0,
  "ErrorMessage": "",
  "Value": true
}
```

Un HTTP 200 indica che la richiesta è stata trattata a livello HTTP. Il successo ASCOM si determina con `ErrorNumber = 0`. Il campo `Value` dipende dall'operazione. Le risposte senza valore usano la struttura delle transazioni e degli errori. HTTP 400 o 500 possono segnalare problemi di richiesta o server, e gli altri stati HTTP mantengono il proprio significato.

| Codice ASCOM | Interpretazione |
| --- | --- |
| 0 | Successo |
| 0x400 / 1024 | Proprietà o metodo non implementato |
| 0x401 / 1025 | Valore non valido |
| 0x402 / 1026 | Valore non impostato |
| 0x407 / 1031 | Dispositivo non connesso |
| 0x408 / 1032 | Dispositivo parcheggiato |
| 0x409 / 1033 | Dispositivo asservito |
| 0x40B / 1035 | Operazione non valida nello stato corrente |
| 0x40C / 1036 | Azione non implementata |
| 0x500–0xFFF | Errori specifici del driver |

Fonti: [API Reference](https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html), [OpenAPI](https://www.ascom-standards.org/api/).

## Interfacce dei dispositivi

Alpaca espone le dieci classi ASCOM. La tabella mostra operazioni rappresentative. Il catalogo esaustivo, comprese firme, enumerazioni, unità, obbligatorietà e versioni, è il [Master Interfaces ASCOM](https://ascom-standards.org/newdocs/index.html) insieme a [OpenAPI](https://www.ascom-standards.org/api/).

| Classe | Letture rappresentative (GET) | Operazioni rappresentative (PUT) |
| --- | --- | --- |
| `camera` | `camerastate`, `imageready`, `imagearray`, `ccdtemperature`, `gain`, `offset`, `binx`, `biny` | `startexposure`, `stopexposure`, `abortexposure`, `cooleron` |
| `telescope` | `rightascension`, `declination`, `altitude`, `azimuth`, `slewing`, `tracking`, `atpark`, `sideofpier` | `slewtocoordinatesasync`, `abortslew`, `park`, `unpark`, `pulseguide` |
| `focuser` | `position`, `ismoving`, `temperature`, `absolute`, `maxstep` | `move`, `halt` |
| `filterwheel` | `position`, `names`, `focusoffsets` | `position` |
| `rotator` | `position`, `mechanicalposition`, `ismoving` | `move`, `moveabsolute`, `movemechanical`, `halt` |
| `switch` | `maxswitch`, `getswitch`, `getswitchvalue`, `getswitchname` | `setswitch`, `setswitchvalue` |
| `covercalibrator` | `coverstate`, `calibratorstate`, `brightness`, `maxbrightness` | `opencover`, `closecover`, `calibratoron`, `calibratoroff` |
| `dome` | `azimuth`, `altitude`, `shutterstatus`, `slewing`, `atpark` | `slewtoazimuth`, `openshutter`, `closeshutter`, `park` |
| `observingconditions` | `temperature`, `humidity`, `pressure`, `windspeed`, `cloudcover`, `skyquality` | `refresh`, `averageperiod` |
| `safetymonitor` | `issafe` | Dipende dalle operazioni comuni supportate |

Le proprietà comuni comprendono `name`, `description`, `driverinfo`, `driverversion`, `interfaceversion`, `connected` e `supportedactions`. Le versioni recenti delle interfacce includono `connect`, `disconnect`, `connecting` e `devicestate`, che permettono rispettivamente una connessione asincrona e la raccolta dello stato operativo in una singola richiesta. Il client deve consultare la versione e le capacità del dispositivo, quali `canslew`, `canpark` o `cansetccdtemperature`. I comandi `action` e gli eventuali comandi specifici del driver possono integrare il modello standard, con semantica fornita dal singolo produttore.

Per esempio `startexposure` usa `Duration` in secondi e `Light` booleano. Una montatura restituisce ascensione retta in ore e declinazione in gradi. Un focheggiatore assoluto indica la posizione in passi. Una lettura può richiedere che il dispositivo sia già connesso. Anche il cambiamento di `Connected` può avere effetti fisici o competere con l'app ZWO. Gli esempi di operazioni PUT sono documentali e non sono stati inviati all'ASIAIR.

Fonti: [Master Interfaces](https://ascom-standards.org/newdocs/index.html), [Telescope](https://ascom-standards.org/newdocs/telescope.html), [Camera](https://ascom-standards.org/alpyca/alpaca.camera.html), [novità delle interfacce](https://ascom-standards.org/newdocs/relnotes.html).

## Trasferimento immagini

`imagearray` e `imagearrayvariant` consentono di recuperare i pixel dell'esposizione. Il client può richiedere il formato binario ImageBytes mediante l'header `Accept: application/imagebytes`. Deve interpretare il `Content-Type` restituito, alimentando il decoder JSON quando il server usa la risposta ordinaria. La codifica Base64 è un'altra modalità storica descritta nella specifica.

ImageBytes v1 definisce 11 campi a 32 bit, per un'intestazione di 44 byte. I campi comprendono versione metadati, errore, transazioni, offset di inizio dei dati, tipo immagine e di trasmissione, rango e dimensioni. La codifica numerica è little-endian. Il decoder deve rispettare l'offset dichiarato e le dimensioni, oltre al tipo dei pixel. Il client può produrre un FITS dai pixel e dai metadati disponibili. Il recupero dei FITS salvati nello storage ASIAIR via SMB rimane una funzione distinta.

Fonti: [API Reference](https://ascom-standards.org/AlpacaDeveloper/ASCOMAlpacaAPIReference.html), [ArrayMetadataV1](https://ascom-standards.org/library/html/Fields_T_ASCOM_Common_Alpaca_ArrayMetadataV1.htm).

## Sicurezza e ambito funzionale

I dispositivi possono usare HTTP, HTTPS e meccanismi di autenticazione supportati. Alcuni manuali ZWO Air descrivono anche un passaggio di autorizzazione. L'accesso va mantenuto sulla LAN e attraverso le procedure legittime del produttore. Le RPC proprietarie ZWO sulla porta 4700 mantengono la loro autenticazione anche quando si usa AIRbridge. L'inoltro TCP lascia intatti i dati HTTP e le credenziali Alpaca eventualmente richieste.

Il protocollo permette a client quali NINA, PHD2 e altri programmi compatibili di accedere ai dispositivi effettivamente pubblicati dal server. Pianificazione ASIAIR, registri di acquisizione, interfaccia utente ZWO, plate solving complessivo e archivio di sessione non hanno un'interfaccia ASCOM generica dedicata. AIRcockpit conserva interesse per queste funzioni attraverso i propri canali documentati.

Fonti: [ASCOM per sviluppatori](https://www.ascom-standards.org/AlpacaDeveloper/Index.htm), [configurazione client](https://ascom-standards.org/library/html/Properties_T_ASCOM_Alpaca_Clients_AlpacaConfiguration.htm), [manuale ZWO ASI585MC Air](https://i.zwoastro.com/wp-content/uploads/2025/05/4823be3cbf3d4074558bda927ebbd258.pdf#page=83).

## AIRbridge e verifica hardware

L'attuale [relay](../airbridge/alpaca_relay.py) riceve richieste UDP dalla LAN IPv4, le inoltra verso l'indirizzo ASIAIR sull'hotspot anche in broadcast e accetta solo annunci dall'IPv4 configurata. Pubblica dinamicamente la porta TCP annunciata (intervallo 1024–65535) sulla LAN, prima di rispondere al client nella rete domestica. Il client usa l'IP di AIRbridge e il contenuto HTTP è inoltrato in entrambe le direzioni.

Il relay supporta un solo dispositivo a monte, la porta discovery predefinita, una rete IPv4 dedicata `/24` ed esige una risposta discovery per aprire il TCP. Per ampliare l'interoperabilità si possono valutare una porta discovery configurabile, la condivisione della socket UDP su Linux e il relay su una porta TCP esplicitamente verificata per server senza discovery. Un indicatore degli annunci ricevuti e dei risultati della Management API permetterebbe di distinguere lo stato del servizio systemd dalla disponibilità di un server Alpaca effettivo.

### Evidenza sperimentale su ASIAIR Mini

- ASIAIR Mini, firmware della famiglia 3.1, versione esatta attuale e versione app da rilevare, Station Mode sull'hotspot AIRbridge.
- Il servizio Alpaca sul Raspberry risultava attivo e l'ASIAIR associato. Tre ricerche successive dalla rete domestica non hanno ottenuto annunci Alpaca.
- La controprova diretta dal Raspberry, con sorgente sull'interfaccia hotspot e destinazione ASIAIR, ha confermato il dispositivo raggiungibile nella tabella dei vicini e la connessione TCP 4700 nativa. Le richieste discovery UDP 32227 in unicast e broadcast sono rimaste senza risposta. Entrambe le porte TCP 32323 e 11111 hanno rifiutato esplicitamente la connessione HTTP. Nessun servizio Alpaca è stato individuato sulle porte standard e note per ZWO Air. Firmware e versione app correnti restano da rilevare.

### Piano di verifica in sola lettura

1. Rilevare modello, firmware, versione app, modalità di rete e IP attuali.
2. Sulla rete dedicata verificare UDP 32227 e acquisire un eventuale annuncio. Provare le porte note della famiglia, 32323 e 11111, esclusivamente con richieste GET alla Management API.
3. In caso di successo registrare versione API, descrizione server ed elenco di classi e versioni effettivamente esposte. Leggere le proprietà di identità e capacità senza cambiare la connessione o lo stato delle periferiche.
4. Ripetere dalla LAN con il relay attivo e confrontare risposte, indirizzo annunciato, porta e disponibilità. Eventuali risposte di autenticazione vanno registrate e gestite secondo la procedura del produttore.
5. Se l'ASIAIR separato risulta privo di servizio, utilizzare un simulatore ufficiale per collaudare il relay e una camera Air documentata per la verifica fisica. [Simulatori ASCOM](https://github.com/ASCOMInitiative/ASCOM.Alpaca.Simulators). [ConformU](https://github.com/ASCOMInitiative/ConformU) comprende prove che possono muovere o modificare un dispositivo, quindi il collaudo completo è riservato al simulatore finché l'utente non autorizza prove fisiche adeguate.

La procedura di installazione del relay è descritta nella [guida AIRbridge](../README.md#optional-ascom-alpaca-relay).

## Possibilità di un adattatore Alpaca per ASIAIR

Un server Alpaca implementato sul Raspberry potrebbe pubblicare classi ASCOM e tradurre le chiamate nelle operazioni proprietarie ZWO verificate. Servirebbero autenticazione supportata, mappatura delle unità, gestione degli stati, degli errori, della concorrenza con l'app e delle capacità reali di ogni periferica. Una prima implementazione sperimentale potrebbe esporre le sole letture accertate con errori standard per le funzioni mancanti. La compatibilità con un'applicazione astronomica deve essere collaudata individualmente. Per lo sviluppo di un server esiste il progetto ufficiale [AlpycaDevice](https://ascom-standards.org/alpycadevice/introduction.html).

Esistono anche progetti che usano hardware ASIAIR come computer Linux con uno stack software differente. [OpenAstro](https://www.openastro.net/docs/) documenta questo approccio per hardware compatibile e [goalpaca](https://pkg.go.dev/github.com/mikefsq/goalpaca-devices/asiair) offre un driver Switch locale per GPIO ASIAIR. Queste implementazioni di terzi dimostrano la possibilità di usare Alpaca con hardware compatibile adottando software specifico. L'eventuale adattatore AIRbridge per il firmware originale rimane un progetto distinto da valutare.
