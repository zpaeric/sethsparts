/*
 * bin_display — the display nodes (ESP32 #2 and #3, identical, same sketch).
 *
 * Listens for ESP-NOW packets from bin_gateway and shows the location on a
 * 4-digit 7-segment module: **drawer on the left pair, bin on the right**, e.g.
 * drawer 12 bin 7 reads "12.07". Every node runs this same firmware; each one is
 * given MY_GROUP below so it shows only its own cabinet.
 *
 * On a 2-digit module there is only room for the bin, and that is what it shows.
 *
 * Board: "ESP32 Dev Module" (esp32:esp32:esp32).
 *
 * Built: 2026-10-15 13:20 PDT
 *   v3: unicast to each receiver's MAC, boot announcement, holds 5 min.
 *   The same stamp is printed by the board at startup.
 * Core:  esp32 by Espressif 3.x  (verified against 3.3.12)
 *
 * Wiring for a TM1637 7-segment module (4 wires, no resistors, no transistors,
 * brightness control built in):
 *
 *      TM1637      ESP32
 *      VCC   ---   3V3      <-- 3V3, NOT 5V: see the note in setup()
 *      GND   ---   GND
 *      CLK   ---   GPIO 25
 *      DIO   ---   GPIO 26
 *
 * No library is needed — the TM1637 two-wire protocol is implemented below, so
 * this compiles with the ESP32 core alone.
 *
 * PROTOCOL: the packet carries magic + version, so a mismatch is caught instead of
 * being drawn as garbage. This sketch wants version 3 (the packet carries which
 * cabinet, the drawer, and the bin); a gateway sending an older version is ignored
 * in silence, so reflash both ends whenever you update either.
 */

#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

// ------------------------------------------------------------------ settings
// MUST match the channel bin_gateway reports on its serial monitor at boot.
// It is your WiFi router's channel. Get it wrong and nothing arrives, silently.
#define WIFI_CHANNEL 6

#define PIN_CLK 25
#define PIN_DIO 26

// How many digits the module physically has: 4 for the common 4-digit modules,
// 2 for a 2-digit one. At 4, the drawer goes in the left pair and the bin in the
// right; at 2, only the bin fits.
#define DIGITS 4

// Light the decimal point between the two pairs ("12.07"). 1 = lit, 0 = plain.
// The dot is the only thing separating drawer 1 bin 2 from drawer 12 bin 0, so
// turning it off makes "0102" ambiguous. Only used when DIGITS is 4.
#define PAIR_SEPARATOR 1

// 2-digit modules only: show a leading zero (7 -> "07") or blank it (7 -> " 7").
// The 4-digit pair display always zero-pads both pairs, so this does not apply there.
#define LEADING_ZERO 0

// Blank the display if nothing has been pushed for this long, so a stale number
// is never mistaken for a live one. 300000 = 5 minutes. 0 = never blank.
#define BLANK_AFTER_MS 300000UL

// 0-7. TM1637 brightness.
#define BRIGHTNESS 5

// ------------------------------------------------------------------- payload
#define BIN_MAGIC 0xB1
#define BIN_VERSION 3

// When this file was last built. Printed at startup, so a board on the bench says
// which build it is running without opening anything.
#define FIRMWARE_STAMP "2026-10-15 13:20 PDT"

// Optional. Which cabinet this board shows. The gateway already sends each receiver
// only its own cabinet's numbers, addressed by MAC, so **leave this at 0** unless you
// want this board to ignore other cabinets' messages on purpose. A message addressed
// to every display (group 0) is always shown.
#define MY_GROUP 0

static const uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

static const uint32_t HELLO_EVERY_MS = 5000;  // until the gateway is heard from

// Sent to the gateway at boot (and retried until it answers) so it knows this
// display has just come up and can send it the current value. This is what makes
// a display that lost power come back correct without a repeating broadcast.
#define HELLO_MAGIC 0xC1
#define HELLO_VERSION 2

struct __attribute__((packed)) HelloMessage {
  uint8_t magic;     // 0xC1
  uint8_t version;   // 1
  uint8_t group;     // this display's cabinet, so the gateway can answer usefully
  uint8_t reserved;
  char built[24];   // the firmware stamp, so the gateway can report it
};

struct __attribute__((packed)) BinMessage {
  uint8_t magic;
  uint8_t version;
  uint8_t group;    // which cabinet this is for
  uint8_t bin;      // 0 = blank the bin pair
  uint8_t drawer;   // 0 = blank the drawer pair
  uint8_t seq;      // changes only when the app actually pushed something
};

// ------------------------------------------------------- TM1637 driver (inline)
static const uint8_t SEG_DIGIT[10] = {
    0x3F,  // 0
    0x06,  // 1
    0x5B,  // 2
    0x4F,  // 3
    0x66,  // 4
    0x6D,  // 5
    0x7D,  // 6
    0x07,  // 7
    0x7F,  // 8
    0x6F,  // 9
};

class TM1637 {
 public:
  TM1637(uint8_t clk, uint8_t dio) : _clk(clk), _dio(dio) {}

  void begin() {
    pinMode(_clk, OUTPUT);
    pinMode(_dio, OUTPUT);
    digitalWrite(_clk, HIGH);
    digitalWrite(_dio, HIGH);
    _command(0x88 | (BRIGHTNESS & 0x07));  // display on, brightness
  }

  void show(const uint8_t *segments, uint8_t count) {
    _start();
    _write(0x40);  // write data to the display register, auto-increment address
    _stop();

    _start();
    _write(0xC0);  // start at digit 0
    for (uint8_t i = 0; i < count; i++) _write(segments[i]);
    _stop();

    _command(0x88 | (BRIGHTNESS & 0x07));
  }

  void blank() {
    uint8_t off[DIGITS] = {0};
    show(off, DIGITS);
  }

 private:
  uint8_t _clk, _dio;

  void _command(uint8_t cmd) {
    _start();
    _write(cmd);
    _stop();
  }

  void _start() {
    pinMode(_dio, OUTPUT);
    digitalWrite(_clk, HIGH);
    digitalWrite(_dio, HIGH);
    delayMicroseconds(3);
    digitalWrite(_dio, LOW);
    delayMicroseconds(3);
    digitalWrite(_clk, LOW);
    delayMicroseconds(3);
  }

  void _stop() {
    pinMode(_dio, OUTPUT);
    digitalWrite(_clk, LOW);
    delayMicroseconds(3);
    digitalWrite(_dio, LOW);
    delayMicroseconds(3);
    digitalWrite(_clk, HIGH);
    delayMicroseconds(3);
    digitalWrite(_dio, HIGH);
    delayMicroseconds(3);
  }

  bool _write(uint8_t byte) {
    for (uint8_t i = 0; i < 8; i++) {
      digitalWrite(_clk, LOW);
      digitalWrite(_dio, (byte & 0x01) ? HIGH : LOW);
      delayMicroseconds(3);
      digitalWrite(_clk, HIGH);
      delayMicroseconds(3);
      byte >>= 1;
    }
    // let the module pull DIO low to acknowledge
    pinMode(_dio, INPUT_PULLUP);
    delayMicroseconds(3);
    digitalWrite(_clk, LOW);
    delayMicroseconds(3);
    digitalWrite(_clk, HIGH);
    bool ack = (digitalRead(_dio) == LOW);
    delayMicroseconds(3);
    digitalWrite(_clk, LOW);
    pinMode(_dio, OUTPUT);
    return ack;
  }
};

TM1637 display(PIN_CLK, PIN_DIO);

// --------------------------------------------------------------------- state
// The ESP-NOW callback runs in the WiFi task, so it must not touch the display:
// flashing with delay() in there blocks that task for hundreds of milliseconds
// and drops packets. The callback only records what arrived; loop() shows it.
volatile uint8_t pendingBin = 0;
volatile uint8_t pendingDrawer = 0;
volatile bool pendingNew = false;
volatile uint8_t lastSeq = 0;
volatile uint32_t lastReceived = 0;

volatile uint8_t shownBin = 0;      // what is on the display now (0 = blank)
volatile uint8_t shownDrawer = 0;   // read by the callback, so both are volatile
uint8_t flashToggles = 0;           // remaining half-cycles of the blink
uint32_t flashNext = 0;
bool flashOn = true;

bool heardGateway = false;   // set by the receive callback
uint32_t nextHelloAt = 0;

void render(uint8_t bin, uint8_t drawer) {
  uint8_t segs[DIGITS];
  for (uint8_t i = 0; i < DIGITS; i++) segs[i] = 0x00;

#if DIGITS >= 4
  // Two pairs, each zero-padded, so it never reads as one run of digits: drawer 1
  // bin 2 must not look like drawer 12 bin 0.
  if (drawer > 0) {
    segs[DIGITS - 4] = SEG_DIGIT[(drawer / 10) % 10];
    segs[DIGITS - 3] = SEG_DIGIT[drawer % 10];
  }
  if (bin > 0) {
    segs[DIGITS - 2] = SEG_DIGIT[(bin / 10) % 10];
    segs[DIGITS - 1] = SEG_DIGIT[bin % 10];
  }
#if PAIR_SEPARATOR
  // The separator sits exactly between the pairs: the left pair's last digit's
  // decimal point, which on a 4-digit module is the same lamp position as the
  // colon, so a module with either fitted reads correctly.
  if (bin > 0 && drawer > 0) segs[DIGITS - 3] |= 0x80;
#endif
#else
  // A 2-digit module: the bin only, because the drawer does not fit.
  if (bin > 0) {
    segs[DIGITS - 1] = SEG_DIGIT[bin % 10];
    if (bin >= 10) {
      segs[DIGITS - 2] = SEG_DIGIT[bin / 10];
    } else {
      segs[DIGITS - 2] = LEADING_ZERO ? SEG_DIGIT[0] : 0x00;
    }
  }
#endif

  display.show(segs, DIGITS);
  shownBin = bin;
  shownDrawer = drawer;
}

// ------------------------------------------------------------------- ESP-NOW
#if ESP_ARDUINO_VERSION_MAJOR >= 3
void onReceive(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
#else
void onReceive(const uint8_t *mac, const uint8_t *data, int len) {
#endif
  if (len != (int)sizeof(BinMessage)) return;

  BinMessage msg;
  memcpy(&msg, data, sizeof(msg));
  if (msg.magic != BIN_MAGIC || msg.version != BIN_VERSION) return;
  // group 0 means "every display", which is what the setup page's test sends, so it
  // is always shown; otherwise a board with a cabinet number ignores other cabinets.
  if (MY_GROUP != 0 && msg.group != 0 && msg.group != MY_GROUP) return;
  heardGateway = true;  // the gateway is there; stop announcing ourselves

  if (msg.seq == lastSeq && msg.bin == shownBin && msg.drawer == shownDrawer) return;
  // Only a new value restarts the blank timer: a repeat of what is already
  // on screen must not keep it alive, or it would never blank at all.
  lastReceived = millis();

  lastSeq = msg.seq;
  pendingBin = msg.bin;
  pendingDrawer = msg.drawer;
  pendingNew = true;  // loop() does the showing
}

void espNowSetup() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();

  // ESP-NOW rides on the WiFi radio, so the receiver must sit on the same
  // channel the gateway is using. This node never joins the network — it just
  // parks on that channel.
  esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
  esp_wifi_set_ps(WIFI_PS_NONE);  // power save off: it drops ESP-NOW packets

  if (esp_now_init() != ESP_OK) {
    Serial.println("[espnow] init FAILED — check nothing else is starting WiFi");
    return;
  }
  esp_now_register_recv_cb(onReceive);
  // the broadcast address is a peer too, so this display can announce itself
  esp_now_peer_info_t broadcastPeer = {};
  memcpy(broadcastPeer.peer_addr, BROADCAST_MAC, 6);
  broadcastPeer.channel = 0;  // 0 = follow the interface's channel
  broadcastPeer.encrypt = false;
  esp_now_add_peer(&broadcastPeer);

  Serial.printf("[espnow] listening on channel %d, group %u, mac %s\n",
                WIFI_CHANNEL, MY_GROUP, WiFi.macAddress().c_str());
  Serial.printf("[espnow] listening on channel %d, group %u, mac %s\n",
                WIFI_CHANNEL, MY_GROUP, WiFi.macAddress().c_str());
}

// ----------------------------------------------------------------------- setup
// Tells the gateway this display is awake. Harmless to repeat: the gateway answers
// with whatever is current, and the display ignores a value it already shows.
void sendHello() {
  HelloMessage hello = {HELLO_MAGIC, HELLO_VERSION, MY_GROUP, 0, FIRMWARE_STAMP};
  esp_now_send(BROADCAST_MAC, (uint8_t *)&hello, sizeof(hello));
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.printf("\n=== bin_display — built %s ===\n", FIRMWARE_STAMP);

  display.begin();
  display.blank();

  // Countdown so you can see it is alive before any data arrives.
  for (int i = 0; i < DIGITS; i++) {
    uint8_t segs[DIGITS] = {0};
    segs[i] = 0x40;  // middle segment only
    display.show(segs, DIGITS);
    delay(180);
  }
  display.blank();

  espNowSetup();
}

void loop() {
  uint32_t now = millis();

  // 0. announce ourselves until the gateway is heard from, so a display that lost
  //    power gets the current value without anything being broadcast on a timer
  if (!heardGateway && now >= nextHelloAt) {
    nextHelloAt = now + HELLO_EVERY_MS;
    sendHello();
  }

  // 1. show whatever the callback recorded
  if (pendingNew) {
    pendingNew = false;
    uint8_t bin = pendingBin;
    uint8_t drawer = pendingDrawer;
    if (bin == 0 && drawer == 0) {
      Serial.println("[loc] blank");
      render(0, 0);
      flashToggles = 0;
    } else {
      // only blink when the location actually changed
      if (bin != shownBin || drawer != shownDrawer) {
        Serial.printf("[loc] drawer %u  bin %u\n", drawer, bin);
        flashToggles = 4;  // four half-cycles = two on/off blinks
        flashNext = now;
      }
      render(bin, drawer);
    }
  }

  // 2. blink, without blocking anything
  if (flashToggles && now >= flashNext) {
    flashToggles--;
    flashOn = !flashOn;
    if (flashOn) {
      render(shownBin, shownDrawer);
    } else {
      display.blank();
    }
    flashNext = now + (flashOn ? 180 : 140);
  }

  // 3. blank a stale reading so it cannot be mistaken for the current location
#if BLANK_AFTER_MS > 0
  if ((shownBin != 0 || shownDrawer != 0) && now - lastReceived > BLANK_AFTER_MS) {
    Serial.println("[loc] blanked (nothing received for a while)");
    render(0, 0);
  }
#endif

  delay(5);
}
