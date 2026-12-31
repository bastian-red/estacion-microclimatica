#include "Ciclo.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "Config.h"
#include "Sensores.h"

const InfoVariable VARIABLES[N_VAR] = {
    {"temperatura", "bme280", "C", 2},  {"humedad", "bme280", "%", 2},
    {"presion", "bme280", "hPa", 2},    {"eco2", "ccs811", "ppm", 0},
    {"tvoc", "ccs811", "ppb", 0},       {"iluminancia", "bh1750", "lx", 1},
    {"lluvia", "yl83", "adc", 0},
};

namespace {
struct Limite { double min, max, tasa; uint16_t repetidos; };  // 0 desactiva la prueba
const Limite LIMITES[N_VAR] = {
    {0, 45, 2.0, 12}, {0, 100, 15, 0}, {950, 1050, 1.5, 12}, {400, 29206, 0, 0},
    {0, 32768, 0, 0}, {0, 125000, 0, 0}, {0, 4095, 0, 0},
};

double redondear(double x, uint8_t decimales) {
    char b[32];
    snprintf(b, sizeof b, "%.*f", int(decimales), x);
    return atof(b);
}
}  // namespace

uint8_t calificar(Seguimiento& s, Variable v, double valor) {
    const Limite& l = LIMITES[v];
    s.iguales = (s.iguales && s.previo == valor) ? uint16_t(s.iguales + (s.iguales < 0xFFFF)) : 1;
    s.previo = valor;
    if (valor < l.min || valor > l.max) return RANGO;
    if (l.tasa > 0 && s.hayBueno && std::fabs(valor - s.bueno) > l.tasa && s.saltos < 3) {
        s.saltos++;
        return TASA;
    }
    s.saltos = 0;
    s.bueno = valor;
    s.hayBueno = true;
    return l.repetidos && s.iguales >= l.repetidos ? PERSISTENCIA : VALIDO;
}

// ------------------------------------------------------------------ formatos

void isoLocal(uint32_t epoca, char (&salida)[48]) {
    uint32_t t = epoca - 5 * 3600, seg = t % 86400;
    // Fecha civil a partir de los días desde 1970 (algoritmo de Howard Hinnant).
    uint32_t z = t / 86400 + 719468, era = z / 146097, doe = z % 146097;
    uint32_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    uint32_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100), mp = (5 * doy + 2) / 153;
    unsigned dia = doy - (153 * mp + 2) / 5 + 1, mes = mp < 10 ? mp + 3 : mp - 9;
    unsigned anio = yoe + era * 400 + (mes <= 2);
    snprintf(salida, sizeof salida, "%04u-%02u-%02uT%02u:%02u:%02u-05:00", anio, mes, dia,
             unsigned(seg / 3600), unsigned(seg / 60 % 60), unsigned(seg % 60));
}

bool formarJson(const Hal& hal, const Lectura& x, char* buf, size_t n) {
    const InfoVariable& v = VARIABLES[x.variable];
    char ts[48];
    isoLocal(x.epoca, ts);
    int k = snprintf(buf, n,
                     "{\"v\":1,\"origen\":\"%s\",\"estacion\":\"%s\",\"sensor\":\"%s\","
                     "\"variable\":\"%s\",\"unidad\":\"%s\",\"valor\":%.*f,\"ts\":\"%s\","
                     "\"bandera\":%u,\"semilla\":%lu,\"confiable\":%s}",
                     hal.origen(), hal.estacion(), v.sensor, v.nombre, v.unidad,
                     int(v.decimales), x.valor, ts, unsigned(x.bandera),
                     static_cast<unsigned long>(hal.semilla()), x.confiable ? "true" : "false");
    return k > 0 && size_t(k) < n;
}

size_t formarLinea(const Lectura& x, char* buf, size_t n) {
    int k = snprintf(buf, n, "%u,%lu,%.*f,%u,%u\n", unsigned(x.variable),
                     static_cast<unsigned long>(x.epoca), int(VARIABLES[x.variable].decimales),
                     x.valor, unsigned(x.bandera), unsigned(x.confiable));
    return k > 0 && size_t(k) < n ? size_t(k) : 0;
}

bool leerLinea(const char* linea, Lectura& x) {
    unsigned v, b, c;
    unsigned long e;
    double valor;
    int fin = 0;
    if (sscanf(linea, "%u,%lu,%lf,%u,%u%n", &v, &e, &valor, &b, &c, &fin) != 5) return false;
    if (linea[fin] != '\0' || v >= N_VAR || b > 4 || c > 1 || !std::isfinite(valor)) return false;
    x = {Variable(v), valor, uint32_t(e), uint8_t(b), c == 1};
    return true;
}

void codificarLora(const Hal& hal, uint32_t epoca, const double (&v)[N_VAR], uint8_t bandera,
                   uint8_t (&s)[BYTES_LORA]) {
    size_t i = 0;
    auto u8 = [&](uint32_t x) { s[i++] = uint8_t(x); };
    auto u16 = [&](double x) {
        uint32_t q = uint32_t(std::fmin(65535, std::fmax(0, std::round(x))));
        u8(q >> 8), u8(q);
    };
    u8(strcmp(hal.origen(), "sintetico") == 0 ? 0x53 : 0x4D);  // 'S' sintético, 'M' medido
    u8(hal.numeroEstacion());
    for (int d = 24; d >= 0; d -= 8) u8(epoca >> d);
    int16_t t = int16_t(std::fmin(32767, std::fmax(-32768, std::round(v[TEMPERATURA] * 100))));
    u8(uint16_t(t) >> 8), u8(uint16_t(t));
    u16(v[HUMEDAD] * 100), u16(v[PRESION] * 10), u16(v[ECO2]), u16(v[TVOC]);
    u16(v[ILUMINANCIA] / 2), u16(v[LLUVIA]);
    u8(bandera);
}

// ---------------------------------------------------------------------- cola

void Cola::iniciar() {
    char b[32] = {0};
    size_t n = hal_.sdLeerPosicion(b, sizeof b - 1);
    b[n < sizeof b ? n : 0] = '\0';
    unsigned long p = 0, comp = 0;
    // La posición se guarda con su complemento para detectar una escritura a medias.
    bool ok = sscanf(b, "%lu,%lu", &p, &comp) == 2 && uint32_t(comp) == ~uint32_t(p);
    uint32_t tam = hal_.sdTamano();
    pos_ = ok && p <= tam ? uint32_t(p) : 0;
    if (tam) {  // un corte de energía pudo dejar una línea sin terminar
        char ultimo = '\n';
        if (hal_.sdLeer(tam - 1, &ultimo, 1) == 1 && ultimo != '\n') hal_.sdAnexar("\n", 1);
    }
}

bool Cola::guardarPosicion() {
    char b[32];
    snprintf(b, sizeof b, "%lu,%lu", static_cast<unsigned long>(pos_),
             static_cast<unsigned long>(uint32_t(~pos_)));
    return hal_.sdGuardarPosicion(b);
}

bool Cola::guardar(const Lectura* x, int n) {
    char buf[64 * N_VAR];
    size_t usado = 0;
    for (int i = 0; i < n; i++) {
        size_t k = formarLinea(x[i], buf + usado, sizeof buf - usado);
        if (!k) return false;
        usado += k;
    }
    return hal_.sdAnexar(buf, usado);
}

int Cola::transmitir(int maximo) {
    int entregadas = 0;
    uint32_t inicial = pos_;
    char linea[64], json[320], tema[64];
    while (entregadas < maximo) {
        size_t n = hal_.sdLeer(pos_, linea, sizeof linea - 1);
        if (!n) break;
        linea[n] = '\0';
        char* fin = strchr(linea, '\n');
        if (!fin) {  // línea dañada más larga que el búfer: se salta por partes
            if (n < sizeof linea - 1) break;
            hal_.evento("sd_linea_danada", "sin fin de línea");
            pos_ += uint32_t(n);
            continue;
        }
        *fin = '\0';
        uint32_t siguiente = pos_ + uint32_t(fin - linea) + 1;
        Lectura x;
        if (!leerLinea(linea, x)) {
            if (fin != linea) hal_.evento("sd_linea_danada", linea);
            pos_ = siguiente;
            continue;
        }
        snprintf(tema, sizeof tema, "%s/%s/%s", hal_.temaBase(), hal_.estacion(),
                 VARIABLES[x.variable].nombre);
        if (!formarJson(hal_, x, json, sizeof json) || !hal_.publicar(tema, json)) break;
        pos_ = siguiente;
        entregadas++;
    }
    if (pos_ != inicial) guardarPosicion();
    return entregadas;
}

// --------------------------------------------------------------------- ciclo

Resultado ejecutarCiclo(Hal& hal, Estado& estado) {
    const uint32_t ahora = hal.epoca();
    if (!ahora) {  // sin hora no hay marca de tiempo que valga
        hal.evento("sin_hora", "NTP no disponible");
        return {0, 0, false};
    }
    Lectura x[N_VAR];
    double valores[N_VAR] = {};
    int n = 0;
    auto agregar = [&](Variable v, double valor, bool confiable) {
        valor = redondear(valor, VARIABLES[v].decimales);
        valores[v] = valor;
        x[n++] = {v, valor, ahora, calificar(estado.control[v], v, valor), confiable};
    };

    // Un sensor que falla deja un evento y no detiene a los demás.
    double t = 0, h = 0, p = 0;
    bool hayClima = Bme280(hal).leer(t, h, p);
    if (hayClima) {
        agregar(TEMPERATURA, t, true);
        agregar(HUMEDAD, h, true);
        agregar(PRESION, p, true);
    } else {
        hal.evento("error_bme280", "sin respuesta o estado inesperado");
    }

    hal.gpio(pines::CCS_WAK, false);
    hal.esperarUs(50);
    Ccs811 gas(hal, estado.gasActivado);
    uint16_t eco2 = 0, tvoc = 0;
    bool confiable = false;
    Gas g = Gas::Error;
    const bool reciente = estado.gasActivado == 0;
    if (!reciente || gas.iniciar(config::MODO_CCS811)) {
        if (reciente) hal.esperarUs(1000000);  // primera muestra en modo 1
        g = gas.leer(eco2, tvoc, confiable);
        if (g != Gas::Error && hayClima && !gas.compensar(t, h)) g = Gas::Error;
    }
    hal.gpio(pines::CCS_WAK, true);
    if (g == Gas::Ok) {
        agregar(ECO2, eco2, confiable);
        agregar(TVOC, tvoc, confiable);
    } else if (g == Gas::Error) {
        estado.gasActivado = 0;  // se reinicia en el próximo ciclo
        hal.evento("error_ccs811", "sin respuesta o en modo arranque");
    }

    double lux = 0;
    bool tope = false;
    if (leerBh1750(hal, config::MTREG, lux, tope)) {
        agregar(ILUMINANCIA, lux, true);
        if (tope) hal.evento("bh1750_saturado", "lectura en el tope del sensor");
    } else {
        hal.evento("error_bh1750", "sin respuesta");
    }

    hal.gpio(pines::LLUVIA_VCC, true);
    hal.esperarUs(10000);
    int ao = hal.analogico(pines::LLUVIA_AO);
    hal.gpio(pines::LLUVIA_VCC, false);
    if (ao >= 0) agregar(LLUVIA, ao, true);
    else hal.evento("error_yl83", "lectura analógica no válida");

    Cola cola(hal);
    cola.iniciar();
    bool guardado = n == 0 || cola.guardar(x, n);
    if (!guardado) hal.evento("error_sd", "no se pudo guardar la muestra");

    int entregadas = 0;
    if (hal.conectar()) {
        entregadas = cola.transmitir(config::LOTE_LECTURAS);
    } else if (n == N_VAR) {
        // Aviso sin confirmación: la muestra sigue pendiente en la cola.
        uint8_t paquete[BYTES_LORA];
        uint8_t peor = 0;
        for (const Lectura& l : x) if (l.bandera > peor) peor = l.bandera;
        codificarLora(hal, ahora, valores, peor, paquete);
        hal.enviarLora(paquete, sizeof paquete);
    }
    hal.desconectar();
    return {n, entregadas, guardado};
}
