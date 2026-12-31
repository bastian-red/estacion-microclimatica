// Firmware en la PC: el hardware lo sirve MicroclimaSim por TCP en 127.0.0.1.
// Uso: program <puerto> <carpeta_sd>
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <stdexcept>
#include <string>

#include "Ciclo.h"

namespace {

// Protocolo de texto: una orden por línea, una respuesta "OK ..." o de fallo por línea.
class Puente {
public:
    explicit Puente(int puerto) {
        fd_ = socket(AF_INET, SOCK_STREAM, 0);
        sockaddr_in d{};
        d.sin_family = AF_INET;
        d.sin_port = htons(uint16_t(puerto));
        inet_pton(AF_INET, "127.0.0.1", &d.sin_addr);
        if (fd_ < 0 || connect(fd_, reinterpret_cast<sockaddr*>(&d), sizeof d) != 0)
            throw std::runtime_error("no se pudo conectar con el simulador");
        int si = 1;
        setsockopt(fd_, IPPROTO_TCP, TCP_NODELAY, &si, sizeof si);
    }
    ~Puente() { if (fd_ >= 0) close(fd_); }
    Puente(const Puente&) = delete;
    Puente& operator=(const Puente&) = delete;

    std::string pedir(const std::string& orden) {
        std::string m = orden + "\n";
        for (size_t i = 0; i < m.size();) {
            ssize_t k = send(fd_, m.data() + i, m.size() - i, MSG_NOSIGNAL);
            if (k <= 0) throw std::runtime_error("conexión perdida al enviar");
            i += size_t(k);
        }
        size_t fin;
        while ((fin = buf_.find('\n')) == std::string::npos) {
            char b[1024];
            ssize_t k = recv(fd_, b, sizeof b, 0);
            if (k <= 0) throw std::runtime_error("conexión perdida al recibir");
            buf_.append(b, size_t(k));
        }
        std::string r = buf_.substr(0, fin);
        buf_.erase(0, fin + 1);
        return r;
    }

private:
    int fd_ = -1;
    std::string buf_;
};

std::string hex(const uint8_t* d, size_t n) {
    std::string s;
    char b[3];
    for (size_t i = 0; i < n; i++) { snprintf(b, sizeof b, "%02x", d[i]); s += b; }
    return s;
}

class HalTcp : public Hal {
public:
    HalTcp(Puente& p, const std::string& sd) : p_(p), datos_(sd + "/cola.csv"), pos_(sd + "/cola.pos") {
        char est[17];
        unsigned num;
        unsigned long sem;
        std::string r = p_.pedir("HOLA 1");
        if (sscanf(r.c_str(), "OK %16s %u %lu", est, &num, &sem) != 3)
            throw std::runtime_error("saludo no válido: " + r);
        estacion_ = est;
        numero_ = uint8_t(num);
        semilla_ = uint32_t(sem);
        std::ofstream(datos_, std::ios::app | std::ios::binary);
    }

    bool i2cEscribir(uint8_t dir, const uint8_t* d, size_t n) override {
        return ok("W " + hex(&dir, 1) + " " + hex(d, n));
    }
    bool i2cLeer(uint8_t dir, uint8_t* d, size_t n) override {
        std::string r = p_.pedir("R " + hex(&dir, 1) + " " + std::to_string(n));
        if (r.size() != 3 + 2 * n || r.compare(0, 3, "OK ") != 0) return false;
        for (size_t i = 0; i < n; i++)
            d[i] = uint8_t(strtoul(r.substr(3 + 2 * i, 2).c_str(), nullptr, 16));
        return true;
    }
    void gpio(uint8_t pin, bool v) override {
        ok("G " + std::to_string(pin) + (v ? " 1" : " 0"));
    }
    int analogico(uint8_t pin) override {
        std::string r = p_.pedir("A " + std::to_string(pin));
        return r.compare(0, 3, "OK ") == 0 ? atoi(r.c_str() + 3) : -1;
    }
    void esperarUs(uint32_t us) override { ok("T " + std::to_string(us)); }
    uint32_t epoca() override {
        std::string r = p_.pedir("E");
        return r.compare(0, 3, "OK ") == 0 ? uint32_t(strtoul(r.c_str() + 3, nullptr, 10)) : 0;
    }

    bool conectar() override { return ok("C 1"); }
    void desconectar() override { ok("C 0"); }
    bool publicar(const char* tema, const char* json) override {
        return ok(std::string("P ") + tema + " " + json);
    }
    bool enviarLora(const uint8_t* d, size_t n) override { return ok("L " + hex(d, n)); }

    uint32_t sdTamano() override {
        std::ifstream f(datos_, std::ios::ate | std::ios::binary);
        return f ? uint32_t(f.tellg()) : 0;
    }
    size_t sdLeer(uint32_t desde, char* b, size_t n) override {
        std::ifstream f(datos_, std::ios::binary);
        f.seekg(desde);
        f.read(b, std::streamsize(n));
        return size_t(f.gcount());
    }
    bool sdAnexar(const char* d, size_t n) override {
        std::ofstream f(datos_, std::ios::app | std::ios::binary);
        f.write(d, std::streamsize(n));
        return bool(f.flush());
    }
    bool sdGuardarPosicion(const char* t) override {
        std::ofstream f(pos_, std::ios::trunc | std::ios::binary);
        f << t;
        return bool(f.flush());
    }
    size_t sdLeerPosicion(char* b, size_t n) override {
        std::ifstream f(pos_, std::ios::binary);
        if (!f) return 0;
        f.read(b, std::streamsize(n));
        return size_t(f.gcount());
    }

    void evento(const char* tipo, const char* detalle) override {
        ok(std::string("V ") + tipo + " " + detalle);
    }
    const char* origen() const override { return "sintetico"; }
    const char* temaBase() const override { return "pic/sim"; }
    const char* estacion() const override { return estacion_.c_str(); }
    uint8_t numeroEstacion() const override { return numero_; }
    uint32_t semilla() const override { return semilla_; }

    bool dormir() { return ok("S"); }  // falso cuando la simulación termina

private:
    bool ok(const std::string& orden) { return p_.pedir(orden).compare(0, 2, "OK") == 0; }
    Puente& p_;
    std::string datos_, pos_, estacion_;
    uint8_t numero_ = 0;
    uint32_t semilla_ = 0;
};

}  // namespace

int main(int argc, char** argv) {
    if (argc != 3) {
        fprintf(stderr, "uso: %s <puerto> <carpeta_sd>\n", argv[0]);
        return 2;
    }
    try {
        Puente puente(atoi(argv[1]));
        HalTcp hal(puente, argv[2]);
        Estado estado{};  // hace de memoria RTC entre ciclos
        do {
            ejecutarCiclo(hal, estado);
        } while (hal.dormir());
    } catch (const std::exception& e) {
        fprintf(stderr, "error: %s\n", e.what());
        return 1;
    }
    return 0;
}
