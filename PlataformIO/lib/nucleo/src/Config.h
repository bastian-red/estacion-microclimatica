// Pines (Anexo 1, figura 2) y parámetros. Los límites repiten los de
// MicroclimaSim/config/calidad.json; una prueba del simulador compara ambos resultados.
#pragma once
#include <cstdint>

namespace pines {
constexpr uint8_t SDA = 21, SCL = 22, CCS_WAK = 25, CCS_INT = 32;
constexpr uint8_t LLUVIA_VCC = 33, LLUVIA_AO = 34, LLUVIA_DO = 35, LED = 2;
constexpr uint8_t SCK = 18, MISO = 19, MOSI = 23, SD_CS = 5;
constexpr uint8_t LORA_NSS = 27, LORA_RST = 14, LORA_DIO0 = 26;

constexpr bool soloEntrada(uint8_t p) { return p >= 34 && p <= 39; }
constexpr bool esFlash(uint8_t p) { return p >= 6 && p <= 11; }
constexpr bool esAdc1(uint8_t p) { return p >= 32 && p <= 39; }

constexpr uint8_t TODOS[] = {SDA, SCL, CCS_WAK, CCS_INT, LLUVIA_VCC, LLUVIA_AO, LLUVIA_DO, LED,
                             SCK, MISO, MOSI, SD_CS, LORA_NSS, LORA_RST, LORA_DIO0};
constexpr uint8_t SALIDAS[] = {CCS_WAK, LLUVIA_VCC, LED, SCK, MOSI, SD_CS, LORA_NSS, LORA_RST};

template <int N>
constexpr bool sinRepetir(const uint8_t (&p)[N]) {
    for (int i = 0; i < N; i++)
        for (int j = i + 1; j < N; j++)
            if (p[i] == p[j] || esFlash(p[i]) || esFlash(p[j])) return false;
    return true;
}
template <int N>
constexpr bool ningunaSoloEntrada(const uint8_t (&p)[N]) {
    for (int i = 0; i < N; i++)
        if (soloEntrada(p[i])) return false;
    return true;
}
// Un error de asignación detiene la compilación.
static_assert(sinRepetir(TODOS), "pin repetido o reservado para la flash");
static_assert(ningunaSoloEntrada(SALIDAS), "salida en un GPIO de solo entrada");
static_assert(esAdc1(LLUVIA_AO), "AO debe estar en ADC1: ADC2 no funciona con WiFi");
}  // namespace pines

namespace config {
constexpr uint32_t PASO_S = 300;
constexpr uint8_t MTREG = 31;         // 69 se satura a pleno sol
constexpr uint8_t MODO_CCS811 = 1;    // 3 consume mucho menos, ver README
constexpr uint32_t ESTABILIZACION_S = 20 * 60;
constexpr int LOTE_LECTURAS = 420;    // 60 muestras de 7 lecturas por ciclo
}  // namespace config
