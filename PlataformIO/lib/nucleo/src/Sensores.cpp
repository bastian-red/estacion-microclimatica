#include "Sensores.h"

#include <cmath>

#include "Config.h"

// ------------------------------------------------------------------ BME280

int32_t bmeTFino(const CalibBme& c, int32_t adc) {
    int32_t v1 = (((adc >> 3) - (int32_t(c.T1) << 1)) * int32_t(c.T2)) >> 11;
    int32_t d = (adc >> 4) - int32_t(c.T1);
    int32_t v2 = (((d * d) >> 12) * int32_t(c.T3)) >> 14;
    return v1 + v2;
}

double bmeTemperatura(int32_t tFino) { return ((tFino * 5 + 128) >> 8) / 100.0; }

double bmePresion(const CalibBme& c, int32_t tFino, int32_t adc) {
    int64_t v1 = int64_t(tFino) - 128000;
    int64_t v2 = v1 * v1 * c.P6;
    v2 += (v1 * c.P5) * (int64_t(1) << 17);
    v2 += int64_t(c.P4) * (int64_t(1) << 35);
    v1 = ((v1 * v1 * c.P3) >> 8) + (v1 * c.P2) * (int64_t(1) << 12);
    v1 = (((int64_t(1) << 47) + v1) * c.P1) >> 33;
    if (v1 == 0) return 0;
    int64_t p = 1048576 - adc;
    p = (((p << 31) - v2) * 3125) / v1;
    v1 = (int64_t(c.P9) * (p >> 13) * (p >> 13)) >> 25;
    v2 = (int64_t(c.P8) * p) >> 19;
    p = ((p + v1 + v2) >> 8) + int64_t(c.P7) * 16;
    return p / 256.0;
}

double bmeHumedad(const CalibBme& c, int32_t tFino, int32_t adc) {
    int32_t v = tFino - 76800;
    v = ((((adc << 14) - int32_t(c.H4) * (1 << 20) - int32_t(c.H5) * v) + 16384) >> 15) *
        (((((((v * int32_t(c.H6)) >> 10) * (((v * int32_t(c.H3)) >> 11) + 32768)) >> 10) +
           2097152) * int32_t(c.H2) + 8192) >> 14);
    v -= ((((v >> 15) * (v >> 15)) >> 7) * int32_t(c.H1)) >> 4;
    if (v < 0) v = 0;
    if (v > 419430400) v = 419430400;
    return (v >> 12) / 1024.0;
}

bool Bme280::registros(uint8_t reg, uint8_t* buf, size_t n) {
    return hal_.i2cEscribir(dir_, &reg, 1) && hal_.i2cLeer(dir_, buf, n);
}

bool Bme280::iniciar() {
    uint8_t id = 0, a[26], h[7];
    if (!registros(0xD0, &id, 1) || id != 0x60) return false;
    if (!registros(0x88, a, sizeof a) || !registros(0xE1, h, sizeof h)) return false;
    auto u = [](const uint8_t* p) { return uint16_t(p[0] | (p[1] << 8)); };
    auto s = [&](const uint8_t* p) { return int16_t(u(p)); };
    auto s12 = [](int v) { return int16_t(v & 0x800 ? v - 4096 : v); };
    c_ = {u(a), s(a + 2), s(a + 4), u(a + 6), s(a + 8), s(a + 10), s(a + 12), s(a + 14),
          s(a + 16), s(a + 18), s(a + 20), s(a + 22), a[25], s(h), h[2],
          s12((h[3] << 4) | (h[4] & 0x0F)), s12((h[5] << 4) | (h[4] >> 4)), int8_t(h[6])};
    return listo_ = true;
}

bool Bme280::leer(double& temperatura, double& humedad, double& presionHpa) {
    if (!listo_ && !iniciar()) return false;
    // ctrl_hum solo vale después de escribir ctrl_meas. H x1, T x2, P x4, modo forzado.
    const uint8_t hum[] = {0xF2, 0x01};
    const uint8_t med[] = {0xF4, uint8_t((2 << 5) | (3 << 2) | 1)};
    if (!hal_.i2cEscribir(dir_, hum, 2) || !hal_.i2cEscribir(dir_, med, 2)) return false;
    uint8_t estado = 0x08;
    for (int i = 0; i < 20 && (estado & 0x08); i++) {
        hal_.esperarUs(5000);
        if (!registros(0xF3, &estado, 1)) return false;
    }
    if (estado & 0x08) return false;
    uint8_t d[8];
    if (!registros(0xF7, d, sizeof d)) return false;
    int32_t p = (int32_t(d[0]) << 12) | (d[1] << 4) | (d[2] >> 4);
    int32_t t = (int32_t(d[3]) << 12) | (d[4] << 4) | (d[5] >> 4);
    int32_t h = (d[6] << 8) | d[7];
    int32_t tf = bmeTFino(c_, t);
    temperatura = bmeTemperatura(tf);
    humedad = bmeHumedad(c_, tf, h);
    presionHpa = bmePresion(c_, tf, p) / 100.0;
    return true;
}

// ------------------------------------------------------------------ CCS811

bool Ccs811::registros(uint8_t reg, uint8_t* buf, size_t n) {
    return hal_.i2cEscribir(dir_, &reg, 1) && hal_.i2cLeer(dir_, buf, n);
}

bool Ccs811::iniciar(uint8_t modo) {
    uint8_t v = 0;
    if (!registros(0x20, &v, 1) || v != 0x81) return false;
    if (!registros(0x00, &v, 1)) return false;
    if (!(v & 0x80)) {
        if (!(v & 0x10)) return false;  // sin aplicación válida
        const uint8_t inicio = 0xF4;    // APP_START, sin datos
        if (!hal_.i2cEscribir(dir_, &inicio, 1)) return false;
        hal_.esperarUs(1000);
        if (!registros(0x00, &v, 1) || !(v & 0x80)) return false;
    }
    const uint8_t cmd[] = {0x01, uint8_t(modo << 4)};
    if (!hal_.i2cEscribir(dir_, cmd, 2)) return false;
    activado_ = hal_.epoca();
    return true;
}

bool Ccs811::compensar(double temperatura, double humedad) {
    auto q = [](double x) { return uint16_t(std::fmin(65535, std::fmax(0, std::round(x * 512)))); };
    uint16_t h = q(humedad), t = q(temperatura + 25);
    const uint8_t cmd[] = {0x05, uint8_t(h >> 8), uint8_t(h), uint8_t(t >> 8), uint8_t(t)};
    return hal_.i2cEscribir(dir_, cmd, sizeof cmd);
}

Gas Ccs811::leer(uint16_t& eco2, uint16_t& tvoc, bool& confiable) {
    uint8_t d[8];
    if (!registros(0x02, d, sizeof d)) return Gas::Error;
    if (!(d[4] & 0x80) || (d[4] & 0x01)) return Gas::Error;  // en arranque o con error
    if (!(d[4] & 0x08)) return Gas::SinDato;
    eco2 = uint16_t((d[0] << 8) | d[1]);
    tvoc = uint16_t((d[2] << 8) | d[3]);
    // Estricto: con segundos enteros la diferencia puede exagerar hasta un segundo.
    confiable = activado_ && hal_.epoca() - activado_ > config::ESTABILIZACION_S;
    return Gas::Ok;
}

// ------------------------------------------------------------------ BH1750

bool leerBh1750(Hal& hal, uint8_t mtreg, double& lux, bool& tope, uint8_t dir) {
    const uint8_t cmds[] = {0x01, uint8_t(0x40 | (mtreg >> 5)), uint8_t(0x60 | (mtreg & 0x1F)),
                            0x20};
    for (uint8_t c : cmds)
        if (!hal.i2cEscribir(dir, &c, 1)) return false;
    hal.esperarUs(uint32_t(180000UL * mtreg / 69));  // tiempo máximo de la hoja de datos
    uint8_t d[2];
    if (!hal.i2cLeer(dir, d, 2)) return false;
    uint16_t crudo = uint16_t((d[0] << 8) | d[1]);
    lux = crudo / 1.2 * 69 / mtreg;
    tope = crudo == 0xFFFF;
    return true;
}
