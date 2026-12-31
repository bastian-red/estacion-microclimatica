// Pruebas del núcleo en la PC: pio test -e pruebas
#include <unity.h>

#include <cstring>
#include <string>
#include <vector>

#include "Ciclo.h"
#include "Config.h"
#include "Sensores.h"

// Hardware mínimo en memoria. El bus no tiene dispositivos salvo que se active el BH1750.
class HalFalso : public Hal {
public:
    std::string sd, pos;
    std::vector<std::string> publicados, eventos, lora;
    std::vector<uint8_t> comandosLuz;
    int permitidos = 1 << 30;
    bool enlace = true, luz = false;
    uint32_t hora = 1769922000;  // 2026-02-01T00:00:00-05:00

    bool i2cEscribir(uint8_t dir, const uint8_t* d, size_t n) override {
        if (dir != 0x23 || !luz) return false;
        comandosLuz.insert(comandosLuz.end(), d, d + n);
        return true;
    }
    bool i2cLeer(uint8_t dir, uint8_t* d, size_t n) override {
        if (dir != 0x23 || !luz) return false;
        memset(d, 0xFF, n);
        return true;
    }
    void gpio(uint8_t, bool) override {}
    int analogico(uint8_t) override { return 4095; }
    void esperarUs(uint32_t) override {}
    uint32_t epoca() override { return hora; }
    bool conectar() override { return enlace; }
    void desconectar() override {}
    bool publicar(const char* t, const char* j) override {
        if (permitidos-- <= 0) return false;
        publicados.push_back(std::string(t) + " " + j);
        return true;
    }
    bool enviarLora(const uint8_t* d, size_t n) override {
        lora.emplace_back(reinterpret_cast<const char*>(d), n);
        return true;
    }
    uint32_t sdTamano() override { return uint32_t(sd.size()); }
    size_t sdLeer(uint32_t desde, char* b, size_t n) override {
        return desde >= sd.size() ? 0 : sd.copy(b, n, desde);
    }
    bool sdAnexar(const char* d, size_t n) override { sd.append(d, n); return true; }
    bool sdGuardarPosicion(const char* t) override { pos = t; return true; }
    size_t sdLeerPosicion(char* b, size_t n) override { return pos.copy(b, n); }
    void evento(const char* t, const char*) override { eventos.push_back(t); }
    const char* origen() const override { return "sintetico"; }
    const char* temaBase() const override { return "pic/sim"; }
    const char* estacion() const override { return "E1"; }
    uint8_t numeroEstacion() const override { return 1; }
    uint32_t semilla() const override { return 2026; }
};

void setUp() {}
void tearDown() {}

void test_vector_bme280() {
    CalibBme c{27504, 26435, -1000, 36477, -10685, 3024, 2855, 140, -7,
               15500, -14600, 6000, 75, 362, 0, 313, 50, 30};
    int32_t tf = bmeTFino(c, 519888);
    TEST_ASSERT_EQUAL(2508, int(bmeTemperatura(tf) * 100 + 0.5));
    TEST_ASSERT_INT_WITHIN(1, 100653, int(bmePresion(c, tf, 415148)));
}

void test_bh1750_mtreg_y_tope() {
    HalFalso h;
    h.luz = true;
    double lux;
    bool tope;
    TEST_ASSERT_TRUE(leerBh1750(h, 31, lux, tope));
    TEST_ASSERT_TRUE(tope);
    TEST_ASSERT_INT_WITHIN(1, 121556, int(lux));
    const std::vector<uint8_t> esperado{0x01, 0x40, 0x7F, 0x20};
    TEST_ASSERT_TRUE(h.comandosLuz == esperado);
}

void test_fecha_local() {
    char b[48];
    isoLocal(1769922300, b);
    TEST_ASSERT_EQUAL_STRING("2026-02-01T00:05:00-05:00", b);
    isoLocal(1835499599, b);  // un día bisiesto
    TEST_ASSERT_EQUAL_STRING("2028-02-29T23:59:59-05:00", b);
}

void test_json_del_contrato() {
    HalFalso h;
    char b[320];
    TEST_ASSERT_TRUE(formarJson(h, {TEMPERATURA, 22.41, 1769922300, 0, true}, b, sizeof b));
    TEST_ASSERT_EQUAL_STRING(
        "{\"v\":1,\"origen\":\"sintetico\",\"estacion\":\"E1\",\"sensor\":\"bme280\","
        "\"variable\":\"temperatura\",\"unidad\":\"C\",\"valor\":22.41,"
        "\"ts\":\"2026-02-01T00:05:00-05:00\",\"bandera\":0,\"semilla\":2026,"
        "\"confiable\":true}", b);
    char corto[40];
    TEST_ASSERT_FALSE(formarJson(h, {TEMPERATURA, 22.41, 1769922300, 0, true}, corto, sizeof corto));
}

void test_lineas_danadas() {
    Lectura x;
    TEST_ASSERT_TRUE(leerLinea("0,1769922300,-3.25,2,1", x));
    TEST_ASSERT_EQUAL(TASA, x.bandera);
    for (const char* mala : {"", "0,17699", "9,1,1,0,1", "0,1,nan,0,1", "0,1,2,7,1", "0,1,2,0,1x"})
        TEST_ASSERT_FALSE_MESSAGE(leerLinea(mala, x), mala);
}

void test_cola_en_orden_tras_corte() {
    HalFalso h;
    Cola c(h);
    c.iniciar();
    for (int i = 0; i < 5; i++) {
        Lectura x{TEMPERATURA, 20.0 + i, 1769922000u + 300u * i, 0, true};
        TEST_ASSERT_TRUE(c.guardar(&x, 1));
    }
    h.permitidos = 2;
    TEST_ASSERT_EQUAL(2, c.transmitir(100));
    h.permitidos = 100;
    Cola despues(h);  // reinicio: la posición se recupera de la tarjeta
    despues.iniciar();
    TEST_ASSERT_EQUAL(3, despues.transmitir(100));
    TEST_ASSERT_TRUE(despues.vacia());
    TEST_ASSERT_EQUAL(5, h.publicados.size());
    for (int i = 0; i < 5; i++) {
        std::string v = "\"valor\":" + std::to_string(20 + i) + ".00";
        TEST_ASSERT_TRUE(h.publicados[i].find(v) != std::string::npos);
    }
}

void test_cola_sobrevive_a_danos() {
    HalFalso h;
    h.sd = "0,1769922000,20.00,0,1\n0,17699";  // corte de energía a media línea
    h.pos = "12,34";                            // posición dañada
    Cola c(h);
    c.iniciar();
    Lectura x{HUMEDAD, 80, 1769922300, 0, true};
    c.guardar(&x, 1);
    TEST_ASSERT_EQUAL(2, c.transmitir(100));
    TEST_ASSERT_EQUAL_STRING("sd_linea_danada", h.eventos.at(0).c_str());
}

void test_control_en_linea() {
    Seguimiento s{};
    TEST_ASSERT_EQUAL(VALIDO, calificar(s, TEMPERATURA, 22));
    TEST_ASSERT_EQUAL(TASA, calificar(s, TEMPERATURA, 28));
    TEST_ASSERT_EQUAL(VALIDO, calificar(s, TEMPERATURA, 22.1));
    TEST_ASSERT_EQUAL(RANGO, calificar(s, TEMPERATURA, 60));
    for (int i = 0; i < 11; i++) TEST_ASSERT_EQUAL(VALIDO, calificar(s, TEMPERATURA, 22.2));
    TEST_ASSERT_EQUAL(PERSISTENCIA, calificar(s, TEMPERATURA, 22.2));
}

void test_ciclo_con_sensores_caidos() {
    HalFalso h;
    h.luz = true;
    Estado e{};
    Resultado r = ejecutarCiclo(h, e);
    TEST_ASSERT_EQUAL(2, r.leidas);  // luz y lluvia siguen
    TEST_ASSERT_EQUAL(2, r.entregadas);
    TEST_ASSERT_EQUAL_STRING("error_bme280", h.eventos.at(0).c_str());
    TEST_ASSERT_EQUAL_STRING("error_ccs811", h.eventos.at(1).c_str());
    h.hora = 0;
    TEST_ASSERT_EQUAL(0, ejecutarCiclo(h, e).leidas);
}

void test_paquete_lora() {
    HalFalso h;
    const double v[N_VAR] = {-1.5, 84.25, 1009.3, 612, 40, 54000, 4095};
    uint8_t p[BYTES_LORA];
    codificarLora(h, 1769922300, v, 2, p);
    // Mismo vector que services/enlace/tests/test_enlace.py en MicroclimaSim.
    const uint8_t esperado[BYTES_LORA] = {0x53, 0x01, 0x69, 0x7E, 0xDE, 0xFC, 0xFF, 0x6A,
                                          0x20, 0xE9, 0x27, 0x6D, 0x02, 0x64, 0x00, 0x28,
                                          0x69, 0x78, 0x0F, 0xFF, 0x02};
    TEST_ASSERT_EQUAL_HEX8_ARRAY(esperado, p, BYTES_LORA);
}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_vector_bme280);
    RUN_TEST(test_bh1750_mtreg_y_tope);
    RUN_TEST(test_fecha_local);
    RUN_TEST(test_json_del_contrato);
    RUN_TEST(test_lineas_danadas);
    RUN_TEST(test_cola_en_orden_tras_corte);
    RUN_TEST(test_cola_sobrevive_a_danos);
    RUN_TEST(test_control_en_linea);
    RUN_TEST(test_ciclo_con_sensores_caidos);
    RUN_TEST(test_paquete_lora);
    return UNITY_END();
}
