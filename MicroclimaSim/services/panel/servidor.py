"""Servidor local del panel. Solo escucha en 127.0.0.1 y no conoce al simulador."""
from __future__ import annotations

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

ESTATICO = Path(__file__).with_name("estatico")
ARCHIVOS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
            "/estilo.css": ("estilo.css", "text/css")}
MAX_CUERPO = 4096


class Motor(Protocol):
    def opciones(self) -> dict: ...
    def estado(self, estacion: str, variable: str, horas: int) -> dict: ...
    def orden(self, nombre: str, datos: dict) -> None: ...
    def csv(self) -> Iterator[str]: ...
    def arrancar(self) -> None: ...
    def detener(self) -> None: ...


def crear(motor: Motor, puerto: int) -> ThreadingHTTPServer:
    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass

        def _responder(self, codigo: int, cuerpo: bytes, tipo: str, **extra: str) -> None:
            self.send_response(codigo)
            self.send_header("Content-Type", f"{tipo}; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; frame-ancestors 'none'")
            for k, v in extra.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()
            self.wfile.write(cuerpo)

        def _json(self, codigo: int, datos: dict) -> None:
            self._responder(codigo, json.dumps(datos, ensure_ascii=False).encode(),
                            "application/json")

        def _local(self) -> bool:
            """Rechaza otros nombres de host: evita que una web ajena use el panel."""
            p = self.server.server_address[1]
            if self.headers.get("Host") in (f"127.0.0.1:{p}", f"localhost:{p}"):
                return True
            self._json(403, {"error": "host no permitido"})
            return False

        def do_GET(self) -> None:
            if not self._local():
                return
            u = urlsplit(self.path)
            if u.path in ARCHIVOS:
                nombre, tipo = ARCHIVOS[u.path]
                self._responder(200, (ESTATICO / nombre).read_bytes(), tipo)
            elif u.path == "/favicon.ico":
                self._responder(204, b"", "image/x-icon")
            elif u.path == "/api/opciones":
                self._json(200, motor.opciones())
            elif u.path == "/api/estado":
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                try:
                    self._json(200, motor.estado(q.get("estacion", ""),
                                                 q.get("variable", "temperatura"),
                                                 int(q.get("horas", "24"))))
                except ValueError as e:
                    self._json(400, {"error": str(e)})
            elif u.path == "/api/lecturas.csv":
                self._responder(200, "".join(motor.csv()).encode(), "text/csv",
                                Content_Disposition='attachment; filename="lecturas_sinteticas.csv"')
            else:
                self._json(404, {"error": "no existe"})

        def do_POST(self) -> None:
            if not self._local():
                return
            nombre = self.path.removeprefix("/api/")
            if self.headers.get_content_type() != "application/json":
                self._json(415, {"error": "se espera application/json"})
                return
            try:
                n = int(self.headers.get("Content-Length", ""))
                if not 0 <= n <= MAX_CUERPO:
                    raise ValueError("cuerpo demasiado grande")
                datos = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(datos, dict):
                    raise ValueError("se espera un objeto")
                motor.orden(nombre, datos)
            except ValueError as e:
                self.close_connection = True
                self._json(400, {"error": str(e)})
                return
            self._json(200, {"ok": True})

    return ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)


def servir(motor: Motor, puerto: int = 8000) -> None:
    with crear(motor, puerto) as s:
        motor.arrancar()
        print(f"Datos simulados. Panel en http://localhost:{s.server_address[1]} (Ctrl+C para salir)",
              flush=True)
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            print()
        finally:
            motor.detener()
