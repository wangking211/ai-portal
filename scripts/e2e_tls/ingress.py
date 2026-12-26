from __future__ import annotations

import argparse
import socket
import ssl
import threading
from http.client import HTTPConnection
from urllib.parse import urlsplit

ROUTES = {
    "www.portal.test": ("127.0.0.1", 3010),
    "edu.portal.test": ("127.0.0.1", 3010),
    "lab.portal.test": ("127.0.0.1", 3010),
    "talent.portal.test": ("127.0.0.1", 3010),
    "app.portal.test": ("127.0.0.1", 3010),
    "admin.portal.test": ("127.0.0.1", 3010),
    "auth.portal.test": ("127.0.0.1", 8100),
    "course.portal.test": ("127.0.0.1", 8201),
    "tutor.portal.test": ("127.0.0.1", 8202),
    "nosite.portal.test": ("127.0.0.1", 3010),
}
STRIP = {
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-forwarded-port",
    "x-portal-site-host",
    "x-portal-internal-token",
    "forwarded",
    "connection",
    "keep-alive",
    "proxy-connection",
    "transfer-encoding",
    "expect",
    "content-length",
}


def _read_headers(conn: socket.socket) -> tuple[str, list[tuple[str, str]], bytes]:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
        if len(data) > 65536:
            raise ValueError("headers too large")
    if b"\r\n\r\n" not in data:
        raise ValueError("incomplete headers")
    raw_headers, rest = data.split(b"\r\n\r\n", 1)
    lines = raw_headers.decode("iso-8859-1").split("\r\n")
    request_line = lines[0]
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        if ":" not in line:
            continue
        name, value = line.split(":", 1)
        headers.append((name.strip(), value.strip()))
    return request_line, headers, rest


def _header(headers: list[tuple[str, str]], name: str) -> str:
    lowered = name.lower()
    for key, value in headers:
        if key.lower() == lowered:
            return value
    return ""


def _read_more(conn: socket.socket, buf: bytes, minimum: int) -> bytes:
    data = buf
    while len(data) < minimum:
        chunk = conn.recv(max(4096, minimum - len(data)))
        if not chunk:
            break
        data += chunk
    return data


def _read_chunked(conn: socket.socket, rest: bytes) -> bytes:
    data = rest
    body = b""
    while True:
        while b"\r\n" not in data:
            chunk = conn.recv(4096)
            if not chunk:
                raise ValueError("incomplete chunk size")
            data += chunk
        line, data = data.split(b"\r\n", 1)
        size = int(line.split(b";", 1)[0], 16)
        if size == 0:
            return body
        data = _read_more(conn, data, size + 2)
        body += data[:size]
        data = data[size + 2 :]


def _read_body(conn: socket.socket, headers: list[tuple[str, str]], rest: bytes) -> bytes:
    encoding = _header(headers, "transfer-encoding").lower()
    if "chunked" in encoding:
        return _read_chunked(conn, rest)
    length = _header(headers, "content-length")
    if not length:
        return b""
    needed = int(length)
    body = rest
    while len(body) < needed:
        chunk = conn.recv(min(65536, needed - len(body)))
        if not chunk:
            break
        body += chunk
    return body[:needed]


def _send(conn: socket.socket, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
    reason = {200: "OK", 301: "Moved Permanently", 302: "Found", 308: "Permanent Redirect", 400: "Bad Request", 404: "Not Found", 502: "Bad Gateway"}.get(status, "OK")
    lines = [f"HTTP/1.1 {status} {reason}"]
    for key, value in headers:
        lines.append(f"{key}: {value}")
    payload = ("\r\n".join(lines) + "\r\n\r\n").encode("iso-8859-1") + body
    conn.sendall(payload)


def _handle(conn: socket.socket, *, tls_port: int, proto: str) -> None:
    try:
        request_line, headers, rest = _read_headers(conn)
        parts = request_line.split(" ")
        if len(parts) < 2:
            import sys
            sys.stderr.write(f"ingress bad request line: {request_line!r}\n")
            body = b'{"detail":"bad request line"}'
            _send(conn, 400, [("Content-Type", "application/json"), ("Content-Length", str(len(body))), ("Connection", "close")], body)
            return
        method, target = parts[0], parts[1]
        host_header = _header(headers, "host")
        hostname = host_header.split(":")[0].strip().lower()
        if proto == "http":
            location_host = hostname or "www.portal.test"
            port = "" if tls_port == 443 else f":{tls_port}"
            location = f"https://{location_host}{port}{target}"
            body = b""
            _send(
                conn,
                308,
                [("Location", location), ("Content-Length", "0"), ("Connection", "close")],
                body,
            )
            return
        route = ROUTES.get(hostname)
        if not route:
            body = b'{"detail":"unknown host"}'
            _send(
                conn,
                404,
                [("Content-Type", "application/json"), ("Content-Length", str(len(body))), ("Connection", "close")],
                body,
            )
            return
        body = _read_body(conn, headers, rest)
        backend = HTTPConnection(route[0], route[1], timeout=20)
        forward = []
        for key, value in headers:
            if key.lower() in STRIP or key.lower() == "host":
                continue
            forward.append((key, value))
        rebuilt_host = hostname if tls_port == 443 else f"{hostname}:{tls_port}"
        if ":" in host_header and host_header.split(":")[-1].isdigit() and tls_port != 443:
            rebuilt_host = f"{hostname}:{tls_port}"
        forward.extend(
            [
                ("Host", rebuilt_host if tls_port != 443 else hostname),
                ("X-Forwarded-Proto", "https"),
                ("X-Forwarded-Host", hostname),
                ("X-Forwarded-Port", str(tls_port)),
                ("Connection", "close"),
            ]
        )
        path = target if target.startswith("/") else urlsplit(target).path or "/"
        if "?" in target:
            path = target
        backend.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for key, value in forward:
            backend.putheader(key, value)
        if body:
            backend.putheader("Content-Length", str(len(body)))
        backend.endheaders()
        if body:
            backend.send(body)
        response = backend.getresponse()
        response_body = response.read()
        out_headers = [("Connection", "close"), ("Content-Length", str(len(response_body)))]
        for key, value in response.getheaders():
            if key.lower() in {"connection", "transfer-encoding", "content-length", "keep-alive"}:
                continue
            out_headers.append((key, value))
        _send(conn, response.status, out_headers, response_body)
        backend.close()
    except Exception as exc:
        try:
            import sys
            sys.stderr.write(f"ingress error: {exc}\n")
            body = b'{"detail":"ingress error"}'
            _send(conn, 502, [("Content-Type", "application/json"), ("Content-Length", str(len(body))), ("Connection", "close")], body)
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _serve(sock: socket.socket, *, tls_port: int, proto: str, context: ssl.SSLContext | None) -> None:
    while True:
        try:
            client, _addr = sock.accept()
        except OSError:
            return
        wrapped = client
        if context is not None:
            try:
                wrapped = context.wrap_socket(client, server_side=True)
            except Exception:
                client.close()
                continue
        thread = threading.Thread(target=_handle, args=(wrapped,), kwargs={"tls_port": tls_port, "proto": proto}, daemon=True)
        thread.start()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--tls-port", type=int, default=443)
    parser.add_argument("--http-port", type=int, default=80)
    args = parser.parse_args()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.set_alpn_protocols(["http/1.1"])
    context.load_cert_chain(args.cert, args.key)
    tls_sock = socket.socket()
    tls_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tls_sock.bind(("127.0.0.1", args.tls_port))
    tls_sock.listen(50)
    http_sock = socket.socket()
    http_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    http_sock.bind(("127.0.0.1", args.http_port))
    http_sock.listen(50)
    threading.Thread(target=_serve, args=(tls_sock,), kwargs={"tls_port": args.tls_port, "proto": "https", "context": context}, daemon=True).start()
    _serve(http_sock, tls_port=args.tls_port, proto="http", context=None)


if __name__ == "__main__":
    main()
