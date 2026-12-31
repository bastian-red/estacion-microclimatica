// Frontera con el hardware. El núcleo no incluye nada de Arduino ni del sistema.
#pragma once
#include <cstddef>
#include <cstdint>

class Hal {
public:
    virtual ~Hal() = default;

    // Bus I2C. Falso si el dispositivo no reconoce la transacción.
    virtual bool i2cEscribir(uint8_t dir, const uint8_t* datos, size_t n) = 0;
    virtual bool i2cLeer(uint8_t dir, uint8_t* datos, size_t n) = 0;

    virtual void gpio(uint8_t pin, bool nivel) = 0;
    virtual int analogico(uint8_t pin) = 0;  // -1 si la lectura no es válida
    virtual void esperarUs(uint32_t us) = 0;
    virtual uint32_t epoca() = 0;  // segundos UTC, 0 si aún no hay hora válida

    // Enlace. publicar() es verdadero solo con entrega confirmada (QoS 1).
    virtual bool conectar() = 0;
    virtual void desconectar() = 0;
    virtual bool publicar(const char* tema, const char* json) = 0;
    virtual bool enviarLora(const uint8_t* datos, size_t n) = 0;

    // microSD: un archivo de datos que solo crece y otro con la posición confirmada.
    virtual uint32_t sdTamano() = 0;
    virtual size_t sdLeer(uint32_t desde, char* buf, size_t n) = 0;
    virtual bool sdAnexar(const char* datos, size_t n) = 0;
    virtual bool sdGuardarPosicion(const char* texto) = 0;
    virtual size_t sdLeerPosicion(char* buf, size_t n) = 0;

    virtual void evento(const char* tipo, const char* detalle) = 0;

    // "medido" en la placa, "sintetico" en el simulador. Nunca se mezclan.
    virtual const char* origen() const = 0;
    virtual const char* temaBase() const = 0;
    virtual const char* estacion() const = 0;
    virtual uint8_t numeroEstacion() const = 0;
    virtual uint32_t semilla() const = 0;
};
