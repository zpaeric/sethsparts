/*
 * bin_gateway — ESP32 #1, the one wired to your WiFi.
 *
 * The inventory app POSTs a location here when you press Locate: which cabinet, the
 * drawer, and the bin. This board sends it to each display node by its MAC address
 * over ESP-NOW, so it knows which displays took the message. Each display only
 * receives its own cabinet's numbers.
 *
 *   app (Django) --HTTP POST /bin--> this board --ESP-NOW unicast--> displays xN
 *                                          <--announce at boot--
 *
 * BEFORE FLASHING: put each display's MAC in the RECEIVERS[] table further down.
 * Each display prints its own MAC when it boots. With the table empty this board
 * says so on the serial monitor and sends nothing.
 *
 * Board: "ESP32 Dev Module" (esp32:esp32:esp32), any plain ESP32 devkit.
 *
 * ---- the LED outlet (added with the 433 transmitter) ------------------------------
 *
 * This board also owns the power to the LED strips. A 433 MHz transmitter on GPIO 25
 * replays the codes of the handheld remote that came with the wireless outlet, so the
 * app can switch the supply without a second board in the chain.
 *
 * Wiring — the module runs at 5 V (range), its data pin accepts 3.3 V logic:
 *
 *   ESP32 5V ──[ ferrite 600R @100MHz ]──┬── FS1000A VCC
 *                                        ├── 10 uF ── GND
 *                                        └── 100 nF ── GND
 *   ESP32 GND ────────────────────────────── FS1000A GND
 *   ESP32 GPIO 25 ────────────────────────── FS1000A ATAD   (data IN)
 *   FS1000A ANT pad ──────────────────────── 17.3 cm straight wire, vertical
 *
 * Keep the bead within 5 mm of the caps and the caps within 5 mm of the VCC pin, and
 * return both caps to the module's own GND — that local loop is half the filter.
 * Nothing but a bare strip belongs under the antenna wire.
 *
 * The remote's codes are learned once on a bench setup (handheld remote + a receiver),
 * then pasted into the four constants below. Until they are set the sketch refuses to
 * transmit and says so on the serial monitor rather than appearing to work.
 *
 * Idle rule: every Locate (/bin push) and every /activity call restarts a three-hour
 * clock. With no activity for three hours the board switches the outlet off on its own
 * clock, so that happens even if the app or the Pi is down.
 * ----------------------------------------------------------------------------------
 *
 * Built: 2026-11-11 18:51 PST
 *   v4: owns the LED outlet over 433 (GPIO 25), three-hour idle off, /activity.
 *   v5: a second outlet on its own code pair; both outlets switch together and share
 *       the three-hour idle timer (/power?on=1&outlet=2 still works, same effect).
 *   v3: unicast to each receiver's MAC, boot announcement, holds 5 min.
 *   The same stamp is printed by the board at startup.
 * Core:  esp32 by Espressif 3.x  (verified against 3.3.12)
 *
 * The app side needs to know this board's address: give it a DHCP reservation in your
 * router. There is no need to give the displays any address.
 */

#include <WiFi.h>
#include <WebServer.h>
#include <esp_now.h>
#include <esp_wifi.h>

// ------------------------------------------------------------------ settings
static const char *WIFI_SSID = "YOUR_WIFI_SSID";   // set for your network
static const char *WIFI_PASS = "YOUR_WIFI_PASSWORD";   // set for your network (never commit the real one)

// Pin this board's address instead of relying on a DHCP reservation. Set to 0 to go
// back to whatever the router hands out (and reserve .27 on the router instead).
#define USE_STATIC_IP 1
static const IPAddress STATIC_IP(192, 168, 88, 27);
static const IPAddress STATIC_GATEWAY(192, 168, 88, 1);
static const IPAddress STATIC_SUBNET(255, 255, 255, 0);
static const IPAddress STATIC_DNS(192, 168, 88, 1);

// Optional. If you set a key in the app's bin-display settings, put the same
// string here and requests without it are rejected. Blank means "no key".
static const char *API_KEY = "";

// No periodic repeat: sends are acknowledged, so the gateway knows whether a
// display took the message. A display that was off gets the current value when it
// announces itself at boot (see HELLO_MAGIC), and a missed send is retried once.

// ------------------------------------------------------------------- payload
// A fixed binary struct rather than JSON: no parser needed on the display side,
// and a truncated or foreign packet is caught by the magic + version check.
// Version 2 added the drawer; version 3 added the cabinet group, so one receiver
// can serve one cabinet. Displays running an older version ignore newer packets
// in silence, so reflash both ends together.
#define BIN_MAGIC 0xB1
#define BIN_VERSION 3

// A locate is sent once and retried at most this many extra times. Without a cap, a
// display that is switched off keeps the retry flag set for ever and the resends starve
// the HTTP server -- the gateway then looks dead to the app.
#define MAX_SEND_ATTEMPTS 3
// A display that was just powered up cannot answer yet: its ESP32 has to boot, join WiFi and
// start ESP-NOW, which takes several seconds. Within this window after the supply comes on,
// keep retrying at a gentle interval instead of giving up after three quick tries.
#define BOOT_GRACE_MS 15000
#define BOOT_GRACE_ATTEMPTS 40
#define BOOT_RETRY_INTERVAL_MS 400

// When this file was last built. Printed at startup, so a board on the bench says
// which build it is running without opening anything.
#define FIRMWARE_STAMP "2026-12-13 14:53 PST"

// A display announces itself with this at boot, and the gateway answers that one
// board with the current value. That is what replaces the old 5-second heartbeat: a
// receiver that lost power comes back correct within a second, and nothing is sent
// while nothing changes. A hello from an address that is not in RECEIVERS[] is
// logged and ignored.
#define HELLO_MAGIC 0xC1
#define HELLO_VERSION 2

struct __attribute__((packed)) HelloMessage {
  uint8_t magic;     // 0xC1
  uint8_t version;   // 1
  uint8_t group;     // the announcing display's cabinet
  uint8_t reserved;  // keeps it 4 bytes, and room to grow
  char built[24];   // the firmware stamp, so the gateway can report it
};

struct __attribute__((packed)) BinMessage {
  uint8_t magic;    // 0xB1
  uint8_t version;  // 3
  uint8_t group;    // which cabinet: the app's container number. 0 = every display
  uint8_t bin;      // 0 = blank the bin pair, 1..99 = show it
  uint8_t drawer;   // 0 = blank the drawer pair, 1..99 = show it
  uint8_t seq;      // increments per push, so displays can spot a repeat
};

// ------------------------------------------------------------------- receivers
// Each display is addressed by its own MAC rather than by broadcast, because
// ESP-NOW unicast is acknowledged: a send that fails names the board that missed
// it, instead of leaving "some display, somewhere" blank. A receiver needs no
// setup to be reachable -- it is passive, it only has to be listening -- and
// these peers are re-added on every boot, so a power cut at either end recovers
// by itself with nothing to re-pair.
//
// Fill in one row per display. To get a display's MAC, plug it in, open the serial
// monitor, and read the line:
//     [espnow] listening on channel 6, group 0, mac 24:6F:28:AA:BB:CC
// The second number is that display's cabinet, and it only ever receives that
// cabinet's numbers -- so a rack's receiver never has to filter anything out.
//
// The all-zero row at the end ends the list, so a table with everything commented
// out still compiles.
struct Receiver {
  uint8_t mac[6];
  uint8_t group;
  bool added;      // accepted as an ESP-NOW peer
  bool acked;      // did its last send get acknowledged?
  bool retry;      // a send was not acknowledged: try that one again
  uint8_t attempts;  // sends for the current location, capped so a dead display cannot spin
  uint32_t lastTry;  // millis of the last send, so grace retries can be spaced out
  uint32_t sent;   // sends it acknowledged
  uint32_t missed;  // sends it did not
  char built[24];   // what the display said it was running, from its hello
};

static const Receiver RECEIVERS[] = {
  {{0x20, 0x50, 0x0D, 0x4E, 0xCD, 0x60}, 1},   // Parts Cabinets (container 1)
  {{0x20, 0x50, 0x0D, 0x4E, 0x61, 0x10}, 2},   // Screw Columns (container 2)
  {{0xB4, 0xBF, 0xE9, 0x69, 0xFF, 0x2C}, 3},   // Rolling Rack 1 (container 3)
  {{0x78, 0x1C, 0x3C, 0xA9, 0xCE, 0x20}, 4},   // Rolling Rack 2 (container 4)
  {{0x00, 0x4B, 0x12, 0x8E, 0xD4, 0x54}, 5},   // Bench Rack (container 5), boxes 1-35
  {{0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, 0},
};
static const size_t RECEIVER_ROWS = sizeof(RECEIVERS) / sizeof(RECEIVERS[0]);

// The configured rows, minus the sentinel, copied here at boot.
Receiver receivers[RECEIVER_ROWS];
size_t receiverCount = 0;

WebServer server(80);
BinMessage current = {BIN_MAGIC, BIN_VERSION, 0, 0, 0, 0};
uint32_t lastBroadcast = 0;
bool espNowReady = false;

// --------------------------------------------------------------------- ESP-NOW
// Declared explicitly because it is defined inside an #if/#else (the callback signature
// changed in core 3.x), and the prototype generator does not reliably pick that up.
#if ESP_ARDUINO_VERSION_MAJOR >= 3
void onHello(const esp_now_recv_info_t *info, const uint8_t *data, int len);
#else
void onHello(const uint8_t *from, const uint8_t *data, int len);
#endif

static bool macIsSet(const uint8_t *mac) {
  for (int i = 0; i < 6; i++) {
    if (mac[i]) return true;
  }
  return false;
}

String macString(const uint8_t *mac) {
  char text[18];
  snprintf(text, sizeof(text), "%02X:%02X:%02X:%02X:%02X:%02X",
           mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  return String(text);
}

static Receiver *receiverFor(const uint8_t *mac) {
  for (size_t i = 0; i < receiverCount; i++) {
    if (memcmp(receivers[i].mac, mac, 6) == 0) return &receivers[i];
  }
  return nullptr;
}

// ---- the power node (bin_power): switch the LED outlet, and tell it we are still busy
// This struct must match the node's byte for byte — it rejects anything shorter.
#define PWR_MAGIC 0xD1
#define PWR_VERSION 1
#define PWR_KIND_COMMAND 1
#define PWR_KIND_ACTIVITY 3

struct __attribute__((packed)) PowerMessage {
  uint8_t magic;
  uint8_t version;
  uint8_t kind;
  uint8_t on;
  uint8_t acked;
  uint16_t rail_mv;
  uint8_t seq;
  char built[20];
};

// Retained for the /status reply and the (now unused) ESP-NOW report branch.
static bool powerNodeKnown = false;
static uint8_t powerOn = 0;
static uint32_t powerOnAt = 0;  // when the supply was switched on, for the boot grace window
// A locate is answered first and carried out in loop(): blocking inside the handler
// keeps the response from leaving the socket, which is what made a cold start look
// like a timeout.
static uint8_t locatePhase = 0;   // 0 idle, 1 supply on, 2 waiting to send
static uint32_t locateDue = 0;
static uint8_t locateGroup = 0, locateBin = 0, locateDrawer = 0;
static uint16_t powerRailMv = 0;
static uint8_t powerAcked = 0;
static char powerBuilt[20] = "";

// ---- the LED outlet, switched by 433 MHz from this board
// Learn the remote's two codes once on a bench setup, then paste them here. rc-switch also
// wants the bit length, and the protocol number if the remote is not protocol 1.
#include <RCSwitch.h>

#define PIN_433_TX 25
#define IDLE_OFF_MS (3UL * 60UL * 60UL * 1000UL)   // three hours with no activity

static const unsigned long CODE_ON = 0x153503;    // paste the learned ON code for ZAP wireless 317-5
static const unsigned long CODE_OFF = 0x15350C;   // paste the learned OFF code
static const unsigned int CODE_BITS = 24;         // paste the learned bit length
static const unsigned int CODE_PROTOCOL = 1;      // paste the learned protocol
static const unsigned int CODE_PULSE = 181;        // learned pulse length, microseconds

// Second outlet (a second Zap/Wireless plug). Same bits/protocol/pulse as the first;
// only the code words differ. Leave both zero and the endpoint reports "no codes"
// instead of inventing a transmission.
static const unsigned long CODE2_ON = 0x151533;          // paste the learned ON code for outlet 2 ZAP  wireless 317-1
static const unsigned long CODE2_OFF = 0x15153C;         // paste the learned OFF code for outlet 2

static RCSwitch rf;
static bool outletOn = false;
static bool outlet2On = false;
static uint32_t lastActivityAt = 0;

static bool codesLearned() {
  return CODE_ON != 0 && CODE_OFF != 0;
}

static bool codes2Learned() {
  return CODE2_ON != 0 && CODE2_OFF != 0;
}

static uint32_t idleMsLeft() {
  if (!outletOn) return 0;
  uint32_t spent = millis() - lastActivityAt;
  return spent >= IDLE_OFF_MS ? 0 : IDLE_OFF_MS - spent;
}

static void switchOutlet(bool on) {
  if (!codesLearned()) {
    Serial.println("[power] no codes pasted yet — learn the remote, then set CODE_ON/CODE_OFF");
    return;
  }
  rf.setProtocol(CODE_PROTOCOL);
  rf.setPulseLength(CODE_PULSE);
  // The cheap transmitter drops frames, so send a short burst like the handheld remote does.
  for (int i = 0; i < 5; i++) {
    rf.send(on ? CODE_ON : CODE_OFF, CODE_BITS);
    delay(60);
  }
  outletOn = on;
  lastActivityAt = millis();
  Serial.printf("[power] outlet %s\n", on ? "on" : "off");
}

// Outlet 2 is independent of the display supply: it does not touch the idle timer, so a
// tool charger or bench light plugged into it is never switched off behind your back.
static void switchOutlet2(bool on) {
  if (!codes2Learned()) {
    Serial.println("[power] outlet 2: no codes pasted yet — set CODE2_ON/CODE2_OFF");
    return;
  }
  rf.setProtocol(CODE_PROTOCOL);
  rf.setPulseLength(CODE_PULSE);
  for (int i = 0; i < 5; i++) {
    rf.send(on ? CODE2_ON : CODE2_OFF, CODE_BITS);
    delay(60);
  }
  outlet2On = on;
  Serial.printf("[power] outlet 2 %s\n", on ? "on" : "off");
}

// The two outlets are switched as a pair and share the three-hour timer: whatever is
// plugged into either one comes on and goes off with the rest of the bench, so there is
// never a state where one is live and the other is not.
static void switchBoth(bool on) {
  switchOutlet(on);
  switchOutlet2(on);
}

// Same signature as before, so every call site is unchanged: a command switches the outlet,
// and activity only restarts the three-hour clock.
static void sendToPowerNode(uint8_t kind, uint8_t on) {
  if (kind == PWR_KIND_ACTIVITY) {
    lastActivityAt = millis();
    return;
  }
  switchBoth(on != 0);
}

#if ESP_ARDUINO_VERSION_MAJOR >= 3
void onSent(const esp_now_send_info_t *info, esp_now_send_status_t status) {
  const uint8_t *dest = info ? info->des_addr : nullptr;
#else
void onSent(const uint8_t *dest, esp_now_send_status_t status) {
#endif
  bool ok = (status == ESP_NOW_SEND_SUCCESS);
  Receiver *r = dest ? receiverFor(dest) : nullptr;
  if (r) {
    r->acked = ok;
    if (ok) {
      r->sent++;
      r->retry = false;
    } else {
      r->missed++;
      // Flagged, not re-sent here: this runs on the radio task, and the resend is
      // done in loop() so nothing slow happens inside the callback. Capped: a display
      // that is off or out of range must not keep the gateway retrying for ever.
      bool grace = powerOnAt && (millis() - powerOnAt < BOOT_GRACE_MS);
      r->retry = (r->attempts < (grace ? BOOT_GRACE_ATTEMPTS : MAX_SEND_ATTEMPTS));
      if (r->retry) {
        // counted when loop() actually re-sends
      } else {
        Serial.printf("[espnow] giving up on %s after %u attempts\n",
                      macString(r->mac).c_str(), (unsigned)r->attempts);
      }
    }
  }
  if (!ok) {
    Serial.printf("[espnow] no acknowledgement from %s\n",
                  dest ? macString(dest).c_str() : "(an unknown receiver)");
  }
}

void espNowSetup() {
  if (esp_now_init() != ESP_OK) {
    Serial.println("[espnow] init FAILED — displays will never update");
    return;
  }
  esp_now_register_send_cb(onSent);
  esp_now_register_recv_cb(onHello);  // displays announce themselves at boot

  for (size_t i = 0; i < RECEIVER_ROWS; i++) {
    if (!macIsSet(RECEIVERS[i].mac)) break;  // the sentinel row: end of the list
    receivers[receiverCount++] = RECEIVERS[i];
  }
  if (receiverCount == 0) {
    Serial.println("[espnow] no receivers configured — put a display's MAC in RECEIVERS[]");
    return;
  }

  for (size_t i = 0; i < receiverCount; i++) {
    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, receivers[i].mac, 6);
    peer.channel = 0;  // 0 = follow the interface's channel
    peer.encrypt = false;
    if (esp_now_add_peer(&peer) == ESP_OK) {
      receivers[i].added = true;
      Serial.printf("[espnow] receiver %u %s group %u\n", i + 1,
                    macString(receivers[i].mac).c_str(), receivers[i].group);
    } else {
      Serial.printf("[espnow] add_peer FAILED for %s — it will not be sent to\n",
                    macString(receivers[i].mac).c_str());
    }
  }
  espNowReady = true;
  Serial.printf("[espnow] ready on channel %d, %u receiver(s)\n",
                WiFi.channel(), receiverCount);
}

// Sends the current value to one receiver, honouring its cabinet. Returns whether it
// was handed to the radio (not whether it was acknowledged -- that arrives later).
static bool sendToReceiver(Receiver &r) {
  if (!r.added) return false;
  // A receiver only gets its own cabinet's numbers. Group 0 means "every display",
  // which is what the setup page's test button sends so that all of them can be
  // checked at once.
  if (r.group != 0 && current.group != 0 && r.group != current.group) return false;
  if (esp_now_send(r.mac, (uint8_t *)&current, sizeof(current)) != ESP_OK) {
    r.acked = false;
    r.missed++;
    Serial.printf("[espnow] send to %s failed to queue\n", macString(r.mac).c_str());
    return false;
  }
  return true;
}

// A display that just booted wants whatever is current, without waiting for the next
// locate. Only answered if something has actually been pushed, so a fresh gateway does
// not send a meaningless zero.
static void answerHello(const uint8_t *mac) {
  Receiver *r = receiverFor(mac);
  if (!r) {
    Serial.printf("[espnow] hello from %s, which is not in RECEIVERS[] -- ignored\n",
                  macString(mac).c_str());
    return;
  }
  if (current.seq == 0) {
    Serial.printf("[espnow] hello from %s, nothing pushed yet -- not answering\n",
                  macString(mac).c_str());
    return;
  }
  if (sendToReceiver(*r)) {
    Serial.printf("[espnow] %s asked on boot (build %s); sent group %u drawer %u bin %u\n",
                  macString(mac).c_str(), r->built[0] ? r->built : "unknown",
                  current.group, current.drawer, current.bin);
  }
}

#if ESP_ARDUINO_VERSION_MAJOR >= 3
void onHello(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  const uint8_t *from = info ? info->src_addr : nullptr;
#else
void onHello(const uint8_t *from, const uint8_t *data, int len) {
#endif
  if (len < (int)sizeof(HelloMessage) || !from) return;
  HelloMessage hello;
  memcpy(&hello, data, sizeof(hello));
  // a power node's status report: same callback, different magic
  if (len >= (int)sizeof(PowerMessage)) {
    PowerMessage pm;
    memcpy(&pm, data, sizeof(pm));
    if (pm.magic == PWR_MAGIC && pm.version == PWR_VERSION) {
      powerNodeKnown = true;
      powerOn = pm.on;
      powerAcked = pm.acked;
      powerRailMv = pm.rail_mv;
      strncpy(powerBuilt, pm.built, sizeof(powerBuilt) - 1);
      return;
    }
  }

  if (hello.magic != HELLO_MAGIC || hello.version != HELLO_VERSION) return;

  Receiver *r = receiverFor(from);
  if (r) {
    strncpy(r->built, hello.built, sizeof(r->built) - 1);
    r->built[sizeof(r->built) - 1] = '\0';
  }
  if (r) {
    // it has only just come up (usually because the supply was off): give it the
    // locate that is on screen now, which it was not alive to receive
    r->attempts = 0;
    r->lastTry = 0;
    r->retry = true;
  }
  answerHello(from);
}

void sendLocation(uint8_t group, uint8_t bin, uint8_t drawer, bool force) {
  current.group = group;
  current.bin = bin;
  current.drawer = drawer;
  if (force) current.seq++;
  lastBroadcast = millis();
  if (!espNowReady) {
    Serial.println("[espnow] not ready — nothing sent");
    return;
  }
  size_t sent = 0;
  for (size_t i = 0; i < receiverCount; i++) {
    receivers[i].attempts = 0;          // a new location starts a fresh attempt budget
    receivers[i].retry = false;
    if (sendToReceiver(receivers[i])) sent++;
  }
  Serial.printf("[loc] group %u  drawer %u  bin %u  seq %u -> %u receiver(s)\n",
                current.group, current.drawer, current.bin, current.seq, sent);
}

// ------------------------------------------------------------------ HTTP handler
// Reads one field out of a body that may be JSON, form encoded, or a bare number,
// without pulling in a JSON parser for two integers:
//   {"bin":7,"drawer":12}   what the app sends
//   bin=7&drawer=12         form encoded
//   7                       bare number (bin only; there is nothing to name a drawer)
int extractField(const String &body, const char *name) {
  int idx = body.indexOf(name);
  if (idx >= 0) {
    int sep = -1;
    for (int i = idx + strlen(name); i < (int)body.length() && i < idx + (int)strlen(name) + 12; i++) {
      if (body[i] == ':' || body[i] == '=') { sep = i; break; }
    }
    if (sep >= 0) return body.substring(sep + 1).toInt();
  }
  return -1;  // not present
}

void handleBin() {
  if (API_KEY[0] != '\0') {
    String provided = server.header("X-Api-Key");
    if (provided.length() == 0) provided = server.arg("key");
    if (provided != API_KEY) {
      server.send(403, "application/json", "{\"error\":\"unauthorized\"}");
      Serial.println("[http] rejected: bad or missing key");
      return;
    }
  }

  String body = server.arg("plain");
  if (body.length() == 0) body = server.arg("bin");

  int bin = extractField(body, "bin");
  if (bin < 0) bin = body.toInt();      // bare number, or 0 if it is not a number
  int drawer = extractField(body, "drawer");
  if (drawer < 0) drawer = 0;           // no drawer sent: the pair just blanks
  int group = extractField(body, "group");
  if (group < 0) group = 0;             // no group sent: every display shows it

  if (bin < 0 || bin > 99 || drawer < 0 || drawer > 99 || group < 0 || group > 99) {
    server.send(400, "application/json",
                "{\"error\":\"group, bin and drawer must be 0-99\"}");
    return;
  }

  // First Locate of a session brings the supply up. The relay, the 433 burst and the
  // strip supply's rise all happen inside this pause; the Scorpio itself stays powered
  // from the Pi's USB, so nothing has to boot. 800 ms only ever applies to the first
  // Locate after an idle-off, and covers inrush sag on the 60 A supply.
    // Answer before doing the work: switching the outlets and talking to five receivers
    // can take seconds on a cold start, and the app should not wait for it.
  server.send(200, "application/json",
              String("{\"ok\":true,\"group\":") + group + ",\"bin\":" + bin +
                  ",\"drawer\":" + drawer + "}");
  server.client().flush();   // get the reply onto the wire before the 433 burst blocks the loop
  locateGroup = (uint8_t)group;
  locateBin = (uint8_t)bin;
  locateDrawer = (uint8_t)drawer;
  locatePhase = 1;   // loop() does the power-on and the sends
}

void handlePower() {
  String on = server.arg("on");
  if (on.length() == 0) on = server.arg("plain");
  int outlet = server.arg("outlet").toInt();
  if (outlet != 2) outlet = 1;          // /power?on=1 keeps meaning the display supply

  // No argument means "what is it doing?" — never a silent switch off. Opening
  // http://<gateway>/power in a browser must not kill the lights.
  if (on.length() == 0) {
    if (outlet == 2) {
      server.send(200, "application/json",
                  String("{\"ok\":true,\"outlet\":2,\"on\":") + (outlet2On ? "true" : "false") +
                      ",\"codes\":" + (codes2Learned() ? "true" : "false") + "}");
      return;
    }
    server.send(200, "application/json",
                String("{\"ok\":true,\"on\":") + (outletOn ? "true" : "false") +
                    ",\"codes\":" + (codesLearned() ? "true" : "false") +
                    ",\"idle_ms_left\":" + idleMsLeft() + "}");
    return;
  }

  bool want = (on == "1" || on == "on" || on == "true");
  if (outlet == 2) {
    switchBoth(want);
    server.send(200, "application/json",
                String("{\"ok\":true,\"outlet\":2,\"on\":") + (want ? "true" : "false") +
                    ",\"codes\":" + (codes2Learned() ? "true" : "false") + "}");
    return;
  }

  sendToPowerNode(PWR_KIND_COMMAND, want ? 1 : 0);
  server.send(200, "application/json",
              String("{\"ok\":true,\"on\":") + (want ? "true" : "false") + "}");
}

void handleActivity() {
  sendToPowerNode(PWR_KIND_ACTIVITY, 0);
  server.send(200, "application/json", "{\"ok\":true}");
}

void handleStatus() {
  String json = String("{\"group\":") + current.group +
                ",\"bin\":" + current.bin +
                ",\"drawer\":" + current.drawer +
                ",\"seq\":" + current.seq +
                ",\"channel\":" + WiFi.channel() +
                ",\"espnow\":" + (espNowReady ? "true" : "false") +
                ",\"ip\":\"" + WiFi.localIP().toString() + "\"" +
                ",\"gateway_build\":\"" + FIRMWARE_STAMP + "\"" +
                ",\"power\":{\"on\":" + (outletOn ? "true" : "false") +
                ",\"codes\":" + (codesLearned() ? "true" : "false") +
                ",\"idle_ms_left\":" + idleMsLeft() +
                ",\"outlet2_on\":" + (outlet2On ? "true" : "false") +
                ",\"codes2\":" + (codes2Learned() ? "true" : "false") +
                ",\"rail_mv\":" + powerRailMv + "}" +
                ",\"receivers\":[";
  for (size_t i = 0; i < receiverCount; i++) {
    Receiver &r = receivers[i];
    if (i) json += ",";
    json += String("{\"mac\":\"") + macString(r.mac) + "\",\"group\":" + r.group +
            ",\"build\":\"" + (r.built[0] ? r.built : "") + "\"" +
            ",\"acked\":" + (r.acked ? "true" : "false") +
            ",\"sent\":" + r.sent + ",\"missed\":" + r.missed + "}";
  }
  json += "]}";
  server.send(200, "application/json", json);
}

void handleRoot() {
  server.send(200, "text/plain",
              "bin_gateway\n"
              "POST /bin {\"group\":G,\"bin\":N,\"drawer\":D}  (0 blanks that pair)\n"
              "GET /status          (per-receiver acknowledgements)\n"
              "\n"
              "Displays announce themselves at boot, so a display that lost power\n"
              "gets the current value within a second -- no broadcast, no timer.\n");
}

// ------------------------------------------------------------------------ setup
void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.printf("\n=== bin_gateway — built %s ===\n", FIRMWARE_STAMP);

  WiFi.mode(WIFI_STA);
#if USE_STATIC_IP
  // before begin(), or the DHCP lease wins and the address changes under the app
  WiFi.config(STATIC_IP, STATIC_GATEWAY, STATIC_SUBNET, STATIC_DNS);
  Serial.printf("using static address %s\n", STATIC_IP.toString().c_str());
#endif
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("connecting to \"%s\"", WIFI_SSID);
  uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    delay(400);
    Serial.print(".");
  }
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("\n[ wifi] FAILED to join — check the name and password.");
    Serial.println("[ wifi] ESP-NOW has no channel to follow, so displays will not work.");
    return;
  }

  // Power save naps the radio between beacons. On a LAN that turns a 2 ms round trip into
  // 100+ ms and makes the app's HTTP pushes hit their timeout. The displays already do this.
  esp_wifi_set_ps(WIFI_PS_NONE);

  Serial.printf("\n[ wifi] connected: %s  channel %d  rssi %d\n",
                WiFi.localIP().toString().c_str(), WiFi.channel(), WiFi.RSSI());
  Serial.printf("[ wifi] NOTE: displays must listen on channel %d "
                "(set WIFI_CHANNEL in bin_display.ino)\n", WiFi.channel());
  Serial.printf("[ wifi] this gateway's MAC, for GATEWAY_MAC in bin_display.ino: %s\n",
                WiFi.macAddress().c_str());

  espNowSetup();

  server.on("/", handleRoot);
  server.on("/bin", HTTP_POST, handleBin);
  server.on("/bin", HTTP_GET, handleBin);  // a browser or curl can poke it too
  server.on("/status", HTTP_GET, handleStatus);
  rf.enableTransmit(PIN_433_TX);
  lastActivityAt = millis();
  Serial.printf("[power] 433 transmitter on GPIO %d, idle off after %lu min\n",
                PIN_433_TX, IDLE_OFF_MS / 60000UL);
  server.on("/power", HTTP_POST, handlePower);
  server.on("/power", HTTP_GET, handlePower);
  server.on("/activity", HTTP_GET, handleActivity);
  server.on("/activity", HTTP_POST, handleActivity);
  server.begin();
  Serial.printf("[http] listening on http://%s/bin\n", WiFi.localIP().toString().c_str());
}

void loop() {
  server.handleClient();

    // carry out whatever /bin queued, now that its reply has been sent
    if (locatePhase == 1) {
      // the reply has already been flushed by the time this runs
      if (!outletOn && codesLearned()) {
        Serial.println("[power] first Locate - switching the supply on");
        switchBoth(true);
        powerOnAt = millis();   // start the boot grace window
      }
      // no delay(800) here: it blocks the web server and delays the reply. Wait in the
      // loop instead, so the sockets keep being serviced.
      locateDue = millis() + 800;
      locatePhase = 2;
    } else if (locatePhase == 2 && (int32_t)(millis() - locateDue) >= 0) {
      sendLocation(locateGroup, locateBin, locateDrawer, true);
      sendToPowerNode(PWR_KIND_ACTIVITY, 0);  // someone is using the app: do not idle off
      locatePhase = 0;
    }

  // Retry only the receivers that did not acknowledge, rather than repeating to
  // all of them on a timer. Nothing is sent while nothing changes.
  if (espNowReady) {
    for (size_t i = 0; i < receiverCount; i++) {
      Receiver &r = receivers[i];
      if (!r.retry) continue;
      r.retry = false;  // one retry per push; onSent may set it again
      bool grace = powerOnAt && (millis() - powerOnAt < BOOT_GRACE_MS);
      if (r.attempts >= (grace ? BOOT_GRACE_ATTEMPTS : MAX_SEND_ATTEMPTS)) {
        r.retry = false;
        continue;
      }
      // while the display is still booting, retry on a timer rather than as fast as the loop
      // runs -- a cold ESP32 needs seconds, not milliseconds
      if (grace && r.lastTry && millis() - r.lastTry < BOOT_RETRY_INTERVAL_MS) continue;
      r.attempts++;
      r.lastTry = millis();
      if (sendToReceiver(r)) {
        Serial.printf("[espnow] retried %s (attempt %u)\n", macString(r.mac).c_str(),
                      (unsigned)r.attempts);
      }
    }
  }

  // three hours with no Locate or search: the outlet goes off on its own clock
  if (outletOn && millis() - lastActivityAt > IDLE_OFF_MS) {
    Serial.println("[power] 3 h with no activity - switching off");
    switchBoth(false);
  }

  // if WiFi drops, say so rather than looking healthy
  static uint32_t lastCheck = 0;
  if (millis() - lastCheck > 10000) {
    lastCheck = millis();
    if (WiFi.status() != WL_CONNECTED) {
      Serial.println("[ wifi] disconnected — trying to reconnect");
      WiFi.reconnect();
    }
  }
}
