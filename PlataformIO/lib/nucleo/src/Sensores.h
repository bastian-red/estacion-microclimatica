// Drivers de BME280, CCS811 y BH1750 sobre la interfaz Hal.
#pragma once
#include "Hal.h"

struct CalibBme {
    uint16_t T1; int16_t T2, T3;
    uint16_t P1; int16_t P2, P3, P4, P5, P6, P7, P8, P9;
    uint8_t H1; int16_t H2; uint8_t H3; int16_t H4, H5; int8_t H6;
};

// Fórmulas enteras de la hoja de datos de Bosch.
int32_t bmeTFino(const CalibBme& c, int32_t adc);
double bmeTemperatura(int32_t tFino);                                // C
double bmePresion(const CalibBme& c, int32_t tFino, int32_t adc);    // Pa
double bmeHumedad(const CalibBme& c, int32_t tFino, int32_t adc);    // %

class Bme280 {
public:
    explicit Bme280(Hal& hal, uint8_t dir = 0x76) : hal_(hal), dir_(dir) {}
    bool leer(double& temperatura, double& humedad, double& presionHpa);

private:
    bool registros(uint8_t reg, uint8_t* buf, size_t n);
    bool iniciar();
    Hal& hal_;
    uint8_t dir_;
    CalibBme c_{};
    bool listo_ = false;
};

enum class Gas : uint8_t { Ok, SinDato, Error };

class Ccs811 {
public:
    // `activado` vive en memoria RTC: hora de activación, 0 si hay que iniciarlo.
    Ccs811(Hal& hal, uint32_t& activado, uint8_t dir = 0x5A)
        : hal_(hal), activado_(activado), dir_(dir) {}
    bool iniciar(uint8_t modo);
    bool compensar(double temperatura, double humedad);
    Gas leer(uint16_t& eco2, uint16_t& tvoc, bool& confiable);

private:
    bool registros(uint8_t reg, uint8_t* buf, size_t n);
    Hal& hal_;
    uint32_t& activado_;
    uint8_t dir_;
};

bool leerBh1750(Hal& hal, uint8_t mtreg, double& lux, bool& tope, uint8_t dir = 0x23);
