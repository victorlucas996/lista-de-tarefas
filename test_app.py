from http.server import ThreadingHTTPServer
import json
import os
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
        self.arquivo_original = app.ARQUIVO_DADOS
        self.tarefas_originais = [dict(t) for t in app.tarefas]
        self.proximo_id_original = app.proximo_id

        app.ARQUIVO_DADOS = os.path.join(self.temp_dir.name, "tarefas.json")
        app.tarefas = [
            {"id": 1, "texto": "Tarefa teste", "concluida": False},
        ]
        app.proximo_id = 2
        app.salvar_tarefas(app.tarefas)

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), app.ServidorSimples)
        self.porta = self.servidor.server_address[1]
        self.thread = threading.Thread(target=self.servidor.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.thread.join(timeout=2)

        app.ARQUIVO_DADOS = self.arquivo_original
        app.tarefas = self.tarefas_originais
        app.proximo_id = self.proximo_id_original
        self.temp_dir.cleanup()

    def _requisitar(self, caminho, metodo="GET", corpo=None):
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
            with urllib.request.urlopen(req) as resp:
                return resp.status, resp.headers, resp.read().decode("utf-8")
        except urllib.error.HTTPError as erro:
            with erro:
                return erro.code, erro.headers, erro.read().decode("utf-8")

    def test_arquivos_estaticos_e_listagem(self):
        for rota, tipo in [
            ("/", "text/html"),
            ("/style.css", "text/css"),
        ]:
            status, headers, _ = self._requisitar(rota)
            self.assertEqual(status, 200)
            self.assertIn(tipo, headers.get("Content-Type", ""))

        status, _, corpo = self._requisitar("/api/tarefas")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo), [{"id": 1, "texto": "Tarefa teste", "concluida": False}])

    def test_post_criar_e_validacoes(self):
        status, _, corpo = self._requisitar("/api/tarefas", metodo="POST", corpo={"texto": "  Nova tarefa  "})
        self.assertEqual(status, 201)
        criada = json.loads(corpo)
        self.assertEqual(criada["id"], 2)
        self.assertEqual(criada["texto"], "Nova tarefa")
        self.assertFalse(criada["concluida"])

        status, _, _ = self._requisitar("/api/tarefas", metodo="POST", corpo={"texto": "   "})
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar("/api/tarefas", metodo="POST", corpo={"texto": 123})
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar(
            "/api/tarefas",
            metodo="POST",
            corpo={"texto": "a" * (app.TAMANHO_MAXIMO_TEXTO + 1)},
        )
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar("/api/tarefas", metodo="POST", corpo=b"{invalido")
        self.assertEqual(status, 400)

    def test_patch_atualizar_e_validacoes(self):
        status, _, corpo = self._requisitar(
            "/api/tarefas?id=1",
            metodo="PATCH",
            corpo={"texto": "Editada", "concluida": True},
        )
        self.assertEqual(status, 200)
        atualizada = json.loads(corpo)
        self.assertEqual(atualizada["texto"], "Editada")
        self.assertTrue(atualizada["concluida"])

        status, _, _ = self._requisitar("/api/tarefas?id=1", metodo="PATCH", corpo={})
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar(
            "/api/tarefas?id=1",
            metodo="PATCH",
            corpo={"concluida": "false"},
        )
        self.assertEqual(status, 400)

        status, _, _ = self._requisitar("/api/tarefas?id=999", metodo="PATCH", corpo={"concluida": False})
        self.assertEqual(status, 404)

        status, _, _ = self._requisitar("/api/tarefas?id=abc", metodo="PATCH", corpo={"concluida": False})
        self.assertEqual(status, 400)

    def test_delete_remover_e_limpar_concluidas(self):
        self._requisitar("/api/tarefas", metodo="POST", corpo={"texto": "Segunda tarefa"})
        self._requisitar("/api/tarefas?id=1", metodo="PATCH", corpo={"concluida": True})

        status, _, corpo = self._requisitar("/api/tarefas/concluidas", metodo="DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo), {"ok": True, "removidas": 1})

        status, _, corpo = self._requisitar("/api/tarefas")
        restantes = json.loads(corpo)
        self.assertEqual(len(restantes), 1)
        self.assertEqual(restantes[0]["id"], 2)

        status, _, corpo = self._requisitar("/api/tarefas?id=2", metodo="DELETE")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo), {"ok": True})

        status, _, _ = self._requisitar("/api/tarefas?id=2", metodo="DELETE")
        self.assertEqual(status, 404)

    def test_erro_ao_salvar_nao_altera_memoria(self):
        with patch("app.salvar_tarefas", side_effect=OSError("Disco cheio")):
            status, _, _ = self._requisitar(
                "/api/tarefas",
                metodo="POST",
                corpo={"texto": "Não deve persistir"},
            )
        self.assertEqual(status, 500)
        self.assertEqual(len(app.tarefas), 1)
        self.assertEqual(app.proximo_id, 2)

    def test_carregar_tarefas_corrompido_cria_backup(self):
        with open(app.ARQUIVO_DADOS, "w", encoding="utf-8") as f:
            f.write("{json quebrado")

        resultado = app.carregar_tarefas()
        self.assertEqual(resultado, app.TAREFAS_INICIAIS)
        self.assertTrue(os.path.exists(f"{app.ARQUIVO_DADOS}.bak"))


if __name__ == "__main__":
    unittest.main()
