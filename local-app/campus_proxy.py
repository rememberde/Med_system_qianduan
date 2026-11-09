import json
import requests
from flask import request, Response
from campus_network import campus_proxies


def register_campus_proxy_routes(app):
    proxy_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    id_system_api_paths = {
        "gpus",
        "upload",
        "upload-dataset",
        "dataset",
        "recognize",
        "runs",
        "run",
        "train",
        "stop",
        "download",
        "download-recognition-results",
    }

    def _build_proxies():
        return campus_proxies()

    @app.route("/api/<path:path>", methods=proxy_methods)
    def proxy_api(path):
        if path.startswith("qptiff_workflow"):
            # qptiff_workflow API 由 flask-app 处理，通过 nginx 转发（flask-app:5200 不对外暴露）
            target_url = f"http://127.0.0.1:8080/api/{path}"
            return _proxy_request(target_url, use_socks=False)
        if path in id_system_api_paths or path.startswith("dataset/") or path.startswith("runs/") or path.startswith("upload") or path.startswith("download"):
            target_url = f"http://172.27.111.135:8000/api/{path}"
            return _proxy_request(target_url)
        target_url = f"http://172.27.111.135:7001/{path}"
        return _proxy_request(target_url)

    @app.route("/socket.io/", defaults={"path": ""}, methods=proxy_methods)
    @app.route("/socket.io/<path:path>", methods=proxy_methods)
    def proxy_id_system_socketio(path):
        suffix = f"/{path}" if path else "/"
        target_url = f"http://172.27.111.135:8000/socket.io{suffix}"
        return _proxy_request(target_url)

    @app.route("/web/<path:path>", methods=proxy_methods)
    def proxy_web(path):
        target_url = f"http://172.27.111.135:7000/{path}"
        if request.method == "POST" and path.startswith("upload/delete/"):
            return _proxy_request(target_url, override_method="DELETE")
        return _proxy_request(target_url)

    @app.route("/cls/<path:path>", methods=proxy_methods)
    def proxy_cls(path):
        target_url = f"http://172.27.111.135:7002/{path}"
        return _proxy_request(target_url)

    @app.route("/flow_api/<path:path>", methods=proxy_methods)
    def proxy_flow_api(path):
        target_url = f"http://172.27.111.135:8089/{path}"
        return _proxy_request(target_url)

    @app.route("/id_system/", defaults={"path": ""}, methods=proxy_methods)
    @app.route("/id_system/<path:path>", methods=proxy_methods)
    def proxy_id_system(path):
        suffix = f"/{path}" if path else ""
        target_url = f"http://172.27.111.135:8000{suffix}"
        return _proxy_request(target_url)

    def _proxy_request(target_url, override_method=None, use_socks=True):
        method = override_method or request.method
        params = request.args
        headers = {k: v for k, v in request.headers.items() if k.lower() != "host"}

        data = request.get_data()
        form_data = request.form.to_dict(flat=True)
        files = None
        if request.files:
            files = {
                name: (f.filename, f.stream, f.mimetype)
                for name, f in request.files.items()
            }
            # requests will rebuild multipart body and boundary.
            headers.pop("Content-Type", None)
            headers.pop("content-type", None)
            headers.pop("Content-Length", None)
            headers.pop("content-length", None)

        try:
            resp = requests.request(
                method=method,
                url=target_url,
                params=params,
                data=form_data if files else data,
                files=files,
                headers=headers,
                cookies=request.cookies,
                allow_redirects=False,
                timeout=600,
                proxies=_build_proxies() if use_socks else None,
            )
        except requests.RequestException as e:
            return Response(
                f"Upstream request error: {str(e)}", status=502, content_type="text/plain"
            )

        # Force socket.io to remain in polling mode in this proxy chain.
        if (
            request.path.startswith("/socket.io")
            and request.args.get("transport") == "polling"
            and resp.status_code == 200
            and resp.content.startswith(b"0{")
        ):
            try:
                payload = json.loads(resp.content[1:].decode("utf-8"))
                if isinstance(payload, dict) and payload.get("upgrades"):
                    payload["upgrades"] = []
                    new_body = ("0" + json.dumps(payload, separators=(",", ":"))).encode("utf-8")
                    resp._content = new_body
            except (ValueError, UnicodeDecodeError):
                pass

        excluded_headers = {"content-encoding", "content-length", "transfer-encoding", "connection"}
        response_headers = [
            (name, value)
            for name, value in resp.headers.items()
            if name.lower() not in excluded_headers
        ]

        return Response(resp.content, resp.status_code, response_headers)
