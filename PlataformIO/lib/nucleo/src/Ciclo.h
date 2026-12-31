// Ciclo de la estación: leer, guardar, transmitir. Dormir lo hace cada plataforma.
#pragma once
#include "Hal.h"

enum Variable : uint8_t { TEMPERATURA, HUMEDAD, PRESION, ECO2, TVOC, ILUMINANCIA, LLUVIA, N_VAR };
struct InfoVariable { const char *nombre, *sensor, *unidad; uint8_t decimales; };
extern const InfoVariable VARIABLES[N_VAR];

enum Bandera : uint8_t { VALIDO = 0, RANGO = 1, TASA = 2, ATIPICO = 3, PERSISTENCIA = 4 };

struct Lectura {
    Variable variable;
    double valor;
    uint32_t epoca;
    uint8_t bandera;
    bool confiable;
};

struct Seguimiento { double bueno, previo; uint16_t iguales; uint8_t saltos; bool hayBueno; };

// Lo que sobrevive al sueño profundo. En el ESP32 va en memoria RTC.
struct Estado {
    uint32_t gasActivado;
    Seguimiento control[N_VAR];
};

// Rango, tasa y persistencia. El filtro de atípicos necesita el futuro: va en el servidor.
uint8_t calificar(Seguimiento& s, Variable v, double valor);

void isoLocal(uint32_t epoca, char (&salida)[48]);  // hora de Perú, UTC-5
bool formarJson(const Hal& hal, const Lectura& x, char* buf, size_t n);
size_t formarLinea(const Lectura& x, char* buf, size_t n);
bool leerLinea(const char* linea, Lectura& x);

constexpr size_t BYTES_LORA = 21;
void codificarLora(const Hal& hal, uint32_t epoca, const double (&v)[N_VAR], uint8_t bandera,
                   uint8_t (&salida)[BYTES_LORA]);

// Cola en microSD. Si se pierde la posición se reenvía todo: el servidor descarta repetidos.
class Cola {
public:
    explicit Cola(Hal& hal) : hal_(hal) {}
    void iniciar();
    bool guardar(const Lectura* x, int n);
    int transmitir(int maximo);  // en orden, se detiene en el primer fallo
    bool vacia() { return pos_ >= hal_.sdTamano(); }

private:
    bool guardarPosicion();
    Hal& hal_;
    uint32_t pos_ = 0;
};

struct Resultado { int leidas, entregadas; bool guardado; };
Resultado ejecutarCiclo(Hal& hal, Estado& estado);
