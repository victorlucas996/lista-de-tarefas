from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

import app


class TestListaDeTarefas(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.banco_original = app.ARQUIVO_BANCO
        app.ARQUIVO_BANCO = os.path.join(self.temp_dir.name, "tarefas_teste.db")
        app.inicializar_banco()

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), app.ServidorSimples)
        self.porta = self.servidor.server_address[1]
        self.thread = threading.Thread(target=self.servidor.serve_forever, daemon=True)
        self.thread.start()

        self.cliente = self._novo_cliente()

    def tearDown(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.thread.join(timeout=2)

        app.ARQUIVO_BANCO = self.banco_original
        self.temp_dir.cleanup()

    def _novo_cliente(self):
        jar = CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def _requisitar(self, caminho, metodo="GET", corpo=None, cliente=None):
        opener = cliente or self.cliente
        url = f"http://127.0.0.1:{self.porta}{caminho}"
        dados = None
        cabecalhos = {}
        if corpo is not None:
            if isinstance(corpo, bytes):
                dados = corpo
            else:
                dados = json.dumps(corpo).encode("utf-8")
            cabecalhos["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=dados, headers=cabecalhos, method=metodo)
        try:
            with opener.open(req) as resp:
                return resp.status, resp.headers, resp.read().decode("utf-8")
        except urllib.error.HTTPError as erro:
            with erro:
                return erro.code, erro.headers, erro.read().decode("utf-8")

    def _cadastrar_e_entrar(self, usuario, senha, cliente=None):
        return self._requisitar(
            "/api/cadastro",
            metodo="POST",
            corpo={"usuario": usuario, "senha": senha},
            cliente=cliente,
        )

    def test_arquivos_estaticos_e_sessao_anonima(self):
        for rota, tipo in [
            ("/", "text/html"),
            ("/style.css", "text/css"),
        ]:
            status, headers, _ = self._requisitar(rota)
            self.assertEqual(status, 200)
            self.assertIn(tipo, headers.get("Content-Type", ""))

        status, _, corpo = self._requisitar("/api/sessao")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo), {"autenticado": False})

        status, _, _ = self._requisitar("/api/tarefas")
        self.assertEqual(status, 401)

    def test_cadastro_login_logout_e_validacoes(self):
        status, _, _ = self._cadastrar_e_entrar("a", "1234")
        self.assertEqual(status, 400)

        status, _, _ = self._cadastrar_e_entrar("victor", "123")
        self.assertEqual(status, 400)

        status, _, corpo = self._cadastrar_e_entrar("Victor", "1234")
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(corpo), {"autenticado": True, "usuario": "victor"})

        status, _, _ = self._cadastrar_e_entrar("victor", "9999")
        self.assertEqual(status, 409)

        status, _, _ = self._requisitar("/api/logout", metodo="POST")
        self.assertEqual(status, 200)

        status, _, _ = self._requisitar("/api/tarefas")
        self.assertEqual(status, 401)

        status, _, _ = self._requisitar(
            "/api/login", metodo="POST", corpo={"usuario": "victor", "senha": "errada"}
        )
        self.assertEqual(status, 401)

        status, _, corpo = self._requisitar(
            "/api/login", metodo="POST", corpo={"usuario": "victor", "senha": "1234"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo)["usuario"], "victor")

    def test_isolamento_entre_usuarios(self):
        cliente_victor = self._novo_cliente()
        cliente_mae = self._novo_cliente()

        self._cadastrar_e_entrar("victor", "1234", cliente=cliente_victor)
        self._cadastrar_e_entrar("mae", "5678", cliente=cliente_mae)

        status, _, corpo = self._requisitar(
            "/api/tarefas",
            metodo="POST",
            corpo={"texto": "Tarefa do Victor"},
            cliente=cliente_victor,
        )
        self.assertEqual(status, 201)
        id_victor = json.loads(corpo)["id"]

        # Mãe não vê a tarefa do Victor
        status, _, corpo = self._requisitar("/api/tarefas", cliente=cliente_mae)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo), [])

        # Mãe não consegue alterar nem apagar a tarefa do Victor
        status, _, _ = self._requisitar(
            f"/api/tarefas?id={id_victor}",
            metodo="PATCH",
            corpo={"concluida": True},
            cliente=cliente_mae,
        )
        self.assertEqual(status, 404)

        status, _, _ = self._requisitar(
            f"/api/tarefas?id={id_victor}",
            metodo="DELETE",
            cliente=cliente_mae,
        )
        self.assertEqual(status, 404)

    def test_crud_tarefas_e_validacoes(self):
        self._cadastrar_e_entrar("esposa", "4321")

        status, _, corpo = self._requisitar(
            "/api/tarefas", metodo="POST", corpo={"texto": "  Comprar café  "}
        )
        self.assertEqual(status, 201)
        t1 = json.loads(corpo)
        self.assertEqual(t1["id"], 1)
        self.assertEqual(t1["texto"], "Comprar café")

        status, _, _ = self._requisitar("/api/tarefas", metodo="POST", corpo={"texto": "   "})
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar(
            "/api/tarefas",
            metodo="POST",
            corpo={"texto": "a" * (app.TAMANHO_MAXIMO_TEXTO + 1)},
        )
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar("/api/tarefas", metodo="POST", corpo=b"{invalido")
        self.assertEqual(status, 400)

        status, _, corpo = self._requisitar(
            f"/api/tarefas?id={t1['id']}",
            metodo="PATCH",
            corpo={"texto": "Comprar café e pão", "concluida": True},
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(corpo)["concluida"])

        status, _, _ = self._requisitar(f"/api/tarefas?id={t1['id']}", metodo="PATCH", corpo={})
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar(
            f"/api/tarefas?id={t1['id']}", metodo="PATCH", corpo={"concluida": "false"}
        )
        self.assertEqual(status, 400)

        _, _, corpo2 = self._requisitar("/api/tarefas", metodo="POST", corpo={"texto": "Segunda"})
        id2 = json.loads(corpo2)["id"]

        status, _, corpo = self._requisitar("/api/tarefas/concluidas", metodo="DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo), {"ok": True, "removidas": 1})

        status, _, _ = self._requisitar(f"/api/tarefas?id={id2}", metodo="DELETE")
        self.assertEqual(status, 200)

        status, _, _ = self._requisitar(f"/api/tarefas?id={id2}", metodo="DELETE")
        self.assertEqual(status, 404)

    def test_erro_no_banco_retorna_500(self):
        with patch("app.conectar_banco", side_effect=sqlite3.OperationalError("Banco bloqueado")):
            status, _, _ = self._requisitar(
                "/api/cadastro",
                metodo="POST",
                corpo={"usuario": "victor", "senha": "1234"},
            )
        self.assertEqual(status, 500)

    def test_wsgi_application(self):
        status_capturado = []
        cabecalhos_capturados = []

        def start_response(status, headers):
            status_capturado.append(status)
            cabecalhos_capturados.append(headers)

        corpo_cadastro = json.dumps({"usuario": "ana", "senha": "1234"}).encode("utf-8")
        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/api/cadastro",
            "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(corpo_cadastro)),
            "wsgi.input": io.BytesIO(corpo_cadastro),
        }
        resposta = b"".join(app.application(environ, start_response))
        self.assertTrue(status_capturado[0].startswith("201"))
        self.assertEqual(json.loads(resposta.decode("utf-8"))["usuario"], "ana")

        cookie_header = next(
            v for k, v in cabecalhos_capturados[0] if k.lower() == "set-cookie"
        )
        cookie_sessao = cookie_header.split(";", 1)[0]

        status_capturado.clear()
        environ_get = {
            "REQUEST_METHOD": "GET",
            "PATH_INFO": "/api/tarefas",
            "QUERY_STRING": "",
            "HTTP_COOKIE": cookie_sessao,
        }
        resposta_get = b"".join(app.application(environ_get, start_response))
        self.assertTrue(status_capturado[0].startswith("200"))
        self.assertEqual(json.loads(resposta_get.decode("utf-8")), [])


if __name__ == "__main__":
    unittest.main()
