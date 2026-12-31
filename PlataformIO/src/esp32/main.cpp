// Firmware en la placa ESP32-WROOM-32. Cada despertar ejecuta un ciclo y vuelve a dormir.
#include <Arduino.h>
#include <LoRa.h>
#include <MQTT.h>
#include <SD.h>
#include <SPI.h>
#include <WiFi.h>
#include <Wire.h>
#include <driver/gpio.h>
#include <esp_sleep.h>
#include <time.h>

#include "Ciclo.h"
#include "Config.h"

#if __has_include("secretos.h")
#include "secretos.h"
#else
#warning "Falta include/secretos.h: se compila con los valores de ejemplo y no habrá enlace"
#include "secretos.ejemplo.h"
#endif

namespace {

constexpr char ARCHIVO[] = "/cola.csv";
constexpr char POSICION[] = "/cola.pos";
constexpr uint32_t MAGICO = 0x50494331;       // "PIC1"
constexpr time_t HORA_MINIMA = 1767225600;    // 2026-01-01: antes no hay hora válida
constexpr uint32_t RESINCRONIZAR_S = 86400;
constexpr uint32_t ESPERA_WIFI_MS = 10000, ESPERA_NTP_MS = 8000;

// Sobreviven al sueño profundo, no a un corte de energía.
RTC_DATA_ATTR uint32_t rtcMagico;
RTC_DATA_ATTR Estado rtcEstado;
RTC_DATA_ATTR uint32_t rtcUltimoNtp;

class HalEsp32 : public Hal {
public:
    HalEsp32() : mqtt_(512) {}

    void iniciar() {
        // CS y NSS en alto antes de usar el SPI compartido.
        for (uint8_t p : {pines::SD_CS, pines::LORA_NSS}) {
            pinMode(p, OUTPUT);
            digitalWrite(p, HIGH);
        }
        gpio_hold_dis(GPIO_NUM_25);
        gpio_hold_dis(GPIO_NUM_33);
        pinMode(pines::CCS_WAK, OUTPUT);
        digitalWrite(pines::CCS_WAK, HIGH);
        pinMode(pines::LLUVIA_VCC, OUTPUT);
        digitalWrite(pines::LLUVIA_VCC, LOW);
        pinMode(pines::LED, OUTPUT);
        pinMode(pines::CCS_INT, INPUT_PULLUP);
        pinMode(pines::LLUVIA_DO, INPUT);
        analogReadResolution(12);
        Wire.begin(pines::SDA, pines::SCL, 100000);
        Wire.setTimeOut(50);  // un dispositivo colgado no detiene el ciclo
        SPI.begin(pines::SCK, pines::MISO, pines::MOSI);
        sd_ = SD.begin(pines::SD_CS);
        if (!sd_) evento("error_sd", "no se detecta la tarjeta");
        if (sd_ && !SD.exists(ARCHIVO)) SD.open(ARCHIVO, FILE_WRITE).close();
    }

    bool i2cEscribir(uint8_t dir, const uint8_t* d, size_t n) override {
        Wire.beginTransmission(dir);
        Wire.write(d, n);
        return Wire.endTransmission() == 0;
    }
    bool i2cLeer(uint8_t dir, uint8_t* d, size_t n) override {
        if (Wire.requestFrom(dir, n) != n) return false;
        for (size_t i = 0; i < n; i++) d[i] = uint8_t(Wire.read());
        return true;
    }
    void gpio(uint8_t pin, bool v) override { digitalWrite(pin, v); }
    int analogico(uint8_t pin) override { return analogRead(pin); }
    void esperarUs(uint32_t us) override {
        delay(us / 1000);
        delayMicroseconds(us % 1000);
    }
    uint32_t epoca() override {
        time_t t = time(nullptr);
        return t >= HORA_MINIMA ? uint32_t(t) : 0;
    }

    bool conectar() override {
        if (!wifi() || !strlen(MQTT_SERVIDOR)) return false;
        mqtt_.begin(MQTT_SERVIDOR, MQTT_PUERTO, red_);
        mqtt_.setOptions(30, true, 3000);
        return mqtt_.connect("estacion-" ESTACION_ID, MQTT_USUARIO, MQTT_CLAVE);
    }
    void desconectar() override {
        if (mqtt_.connected()) mqtt_.disconnect();
        WiFi.disconnect(true);
        WiFi.mode(WIFI_OFF);
    }
    bool publicar(const char* tema, const char* json) override {
        return mqtt_.publish(tema, json, int(strlen(json)), false, 1);  // espera el PUBACK
    }
    bool enviarLora(const uint8_t* d, size_t n) override {
        LoRa.setPins(pines::LORA_NSS, pines::LORA_RST, pines::LORA_DIO0);
        if (!LoRa.begin(915E6)) {
            evento("error_lora", "RFM95W sin respuesta");
            return false;
        }
        LoRa.setSpreadingFactor(9);
        LoRa.enableCrc();
        LoRa.beginPacket();
        LoRa.write(d, n);
        bool ok = LoRa.endPacket() == 1;
        LoRa.sleep();
        return ok;
    }

    uint32_t sdTamano() override {
        File f = abrir(ARCHIVO);
        return f ? uint32_t(f.size()) : 0;
    }
    size_t sdLeer(uint32_t desde, char* b, size_t n) override {
        File f = abrir(ARCHIVO);
        if (!f || !f.seek(desde)) return 0;
        return f.read(reinterpret_cast<uint8_t*>(b), n);
    }
    bool sdAnexar(const char* d, size_t n) override {
        if (!sd_) return false;
        File f = SD.open(ARCHIVO, FILE_APPEND);
        return f && f.write(reinterpret_cast<const uint8_t*>(d), n) == n;
    }
    bool sdGuardarPosicion(const char* t) override {
        if (!sd_) return false;
        File f = SD.open(POSICION, FILE_WRITE);
        return f && f.print(t) == strlen(t);
    }
    size_t sdLeerPosicion(char* b, size_t n) override {
        if (!sd_ || !SD.exists(POSICION)) return 0;
        File f = SD.open(POSICION, FILE_READ);
        return f ? f.read(reinterpret_cast<uint8_t*>(b), n) : 0;
    }

    void evento(const char* tipo, const char* detalle) override {
        Serial.printf("[%lu] %s: %s\n", static_cast<unsigned long>(epoca()), tipo, detalle);
        for (int i = 0; i < 2; i++) {
            digitalWrite(pines::LED, HIGH);
            delay(40);
            digitalWrite(pines::LED, LOW);
            delay(40);
        }
    }
    const char* origen() const override { return "medido"; }
    const char* temaBase() const override { return "pic"; }
    const char* estacion() const override { return ESTACION_ID; }
    uint8_t numeroEstacion() const override { return ESTACION_NUMERO; }
    uint32_t semilla() const override { return 0; }  // un dato medido no tiene semilla

    void sincronizarHora() {
        if (epoca() && epoca() - rtcUltimoNtp < RESINCRONIZAR_S) return;
        if (!wifi()) return;
        configTime(0, 0, "pool.ntp.org", "time.google.com");
        struct tm t;
        if (getLocalTime(&t, ESPERA_NTP_MS) && epoca()) rtcUltimoNtp = epoca();
        else evento("error_ntp", "sin respuesta del servidor de hora");
        desconectar();
    }

private:
    File abrir(const char* ruta) { return sd_ ? SD.open(ruta, FILE_READ) : File(); }
    bool wifi() {
        if (WiFi.status() == WL_CONNECTED) return true;
        WiFi.mode(WIFI_STA);
        WiFi.begin(WIFI_RED, WIFI_CLAVE);
        for (uint32_t t0 = millis(); millis() - t0 < ESPERA_WIFI_MS; delay(50))
            if (WiFi.status() == WL_CONNECTED) return true;
        return false;
    }
    bool sd_ = false;
    WiFiClient red_;
    MQTTClient mqtt_;
};

void dormir(uint32_t segundos) {
    // El CCS811 sigue alimentado y midiendo; WAK en alto solo apaga su I2C.
    digitalWrite(pines::CCS_WAK, HIGH);
    digitalWrite(pines::LLUVIA_VCC, LOW);
    gpio_hold_en(GPIO_NUM_25);
    gpio_hold_en(GPIO_NUM_33);
    gpio_deep_sleep_hold_en();
    Serial.flush();
    esp_sleep_enable_timer_wakeup(uint64_t(segundos) * 1000000ULL);
    esp_deep_sleep_start();
}

}  // namespace

void setup() {
    Serial.begin(115200);
    if (rtcMagico != MAGICO) {
        rtcEstado = Estado{};
        rtcUltimoNtp = 0;
        rtcMagico = MAGICO;
    }
    static HalEsp32 hal;
    hal.iniciar();
    hal.sincronizarHora();
    Resultado r = ejecutarCiclo(hal, rtcEstado);
    Serial.printf("leidas=%d entregadas=%d guardado=%d\n", r.leidas, r.entregadas, r.guardado);
    // Se alinea con múltiplos del periodo para que las cuatro estaciones coincidan.
    uint32_t t = hal.epoca();
    dormir(t ? config::PASO_S - t % config::PASO_S : 60);
}

void loop() {}
