"""
Backend bem simples em Python (usando apenas bibliotecas nativas, sem precisar instalar nada).
Ele faz duas coisas:
1. Entrega os arquivos do Frontend (index.html e style.css) para o navegador.
2. Disponibiliza uma API simples (/api/tarefas) para listar, criar, atualizar e remover tarefas,
   salvando os dados em um arquivo JSON local (tarefas.json).
"""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from urllib.parse import parse_qs, urlparse

# Pasta onde este arquivo está salvo (para encontrar o HTML, o CSS e o JSON)
PASTA_ATUAL = os.path.dirname(os.path.abspath(__file__))
ARQUIVO_DADOS = os.path.join(PASTA_ATUAL, "tarefas.json")
PORTA = 8000

TAREFAS_INICIAIS = [
    {"id": 1, "texto": "Aprender o básico de HTML e CSS", "concluida": False},
    {"id": 2, "texto": "Conectar o Frontend com o Backend Python", "concluida": False},
]


def carregar_tarefas():
    """Carrega as tarefas do arquivo JSON ou cria a lista inicial se ele não existir."""
    if not os.path.exists(ARQUIVO_DADOS):
        salvar_tarefas(TAREFAS_INICIAIS)
        return [dict(t) for t in TAREFAS_INICIAIS]

    try:
        with open(ARQUIVO_DADOS, "r", encoding="utf-8") as arquivo:
            dados = json.load(arquivo)
        return [
            {
                "id": int(t["id"]),
                "texto": str(t["texto"]),
                "concluida": bool(t.get("concluida", False)),
            }
            for t in dados
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return [dict(t) for t in TAREFAS_INICIAIS]


def salvar_tarefas(lista_tarefas):
    """Salva a lista de tarefas no arquivo JSON."""
    with open(ARQUIVO_DADOS, "w", encoding="utf-8") as arquivo:
        json.dump(lista_tarefas, arquivo, ensure_ascii=False, indent=2)


tarefas = carregar_tarefas()
proximo_id = max((t["id"] for t in tarefas), default=0) + 1


class ServidorSimples(BaseHTTPRequestHandler):
    """Recebe os pedidos (requisições) do navegador e envia as respostas."""

    def enviar_arquivo(self, nome_arquivo, tipo_conteudo):
        caminho = os.path.join(PASTA_ATUAL, nome_arquivo)
        try:
            with open(caminho, "rb") as arquivo:
                conteudo = arquivo.read()
            self.send_response(200)
            self.send_header("Content-Type", tipo_conteudo)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(conteudo)
        except FileNotFoundError:
            self.send_error(404, f"Arquivo não encontrado: {nome_arquivo}")

    def enviar_json(self, status, dados):
        resposta = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(resposta)

    def do_GET(self):
        """Chamado quando o navegador pede uma página, arquivo ou dados."""
        rota = urlparse(self.path).path

        if rota == "/":
            self.enviar_arquivo("index.html", "text/html; charset=utf-8")
        elif rota == "/style.css":
            self.enviar_arquivo("style.css", "text/css; charset=utf-8")
        elif rota == "/api/tarefas":
            self.enviar_json(200, tarefas)
        else:
            self.enviar_json(404, {"erro": "Rota não encontrada"})

    def _ler_json(self):
        """Lê e converte o corpo da requisição de JSON para dicionário Python."""
        tamanho = int(self.headers.get("Content-Length", 0))
        corpo = self.rfile.read(tamanho).decode("utf-8")
        try:
            dados = json.loads(corpo)
        except json.JSONDecodeError:
            self.enviar_json(400, {"erro": "JSON inválido"})
            return None

        if not isinstance(dados, dict):
            self.enviar_json(400, {"erro": "JSON deve ser um objeto"})
            return None
        return dados

    def _obter_id_query(self):
        """Extrai e valida o parâmetro ?id=... da URL."""
        parametros = parse_qs(urlparse(self.path).query)
        try:
            return int(parametros.get("id", [""])[0])
        except ValueError:
            self.enviar_json(400, {"erro": "ID inválido"})
            return None

    def do_POST(self):
        """Chamado quando o navegador envia dados novos para o servidor."""
        global proximo_id
        rota = urlparse(self.path).path

        if rota != "/api/tarefas":
            self.enviar_json(404, {"erro": "Rota não encontrada"})
            return

        dados = self._ler_json()
        if dados is None:
            return

        texto = str(dados.get("texto", "")).strip()
        if not texto:
            self.enviar_json(400, {"erro": "Digite uma tarefa antes de enviar"})
            return

        nova_tarefa = {"id": proximo_id, "texto": texto, "concluida": False}
        proximo_id += 1
        tarefas.append(nova_tarefa)
        salvar_tarefas(tarefas)

        self.enviar_json(201, nova_tarefa)

    def do_PATCH(self):
        """Atualiza o texto ou o status (concluida) de uma tarefa pelo id."""
        if urlparse(self.path).path != "/api/tarefas":
            self.enviar_json(404, {"erro": "Rota não encontrada"})
            return

        id_alvo = self._obter_id_query()
        if id_alvo is None:
            return

        tarefa = next((t for t in tarefas if t["id"] == id_alvo), None)
        if tarefa is None:
            self.enviar_json(404, {"erro": "Tarefa não encontrada"})
            return

        dados = self._ler_json()
        if dados is None:
            return

        if "texto" in dados:
            novo_texto = str(dados["texto"]).strip()
            if not novo_texto:
                self.enviar_json(400, {"erro": "O texto da tarefa não pode ficar vazio"})
                return
            tarefa["texto"] = novo_texto

        if "concluida" in dados:
            tarefa["concluida"] = bool(dados["concluida"])

        salvar_tarefas(tarefas)
        self.enviar_json(200, tarefa)

    def do_DELETE(self):
        """Chamado quando o navegador pede para apagar uma tarefa pelo id."""
        if urlparse(self.path).path != "/api/tarefas":
            self.enviar_json(404, {"erro": "Rota não encontrada"})
            return

        id_alvo = self._obter_id_query()
        if id_alvo is None:
            return

        global tarefas
        antes = len(tarefas)
        tarefas = [t for t in tarefas if t["id"] != id_alvo]

        if len(tarefas) == antes:
            self.enviar_json(404, {"erro": "Tarefa não encontrada"})
            return

        salvar_tarefas(tarefas)
        self.enviar_json(200, {"ok": True})


if __name__ == "__main__":
    servidor = HTTPServer(("127.0.0.1", PORTA), ServidorSimples)
    print(f"Servidor rodando! Abra no navegador: http://127.0.0.1:{PORTA}")
    print("Para parar o servidor, pressione Ctrl + C no terminal.")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
        servidor.server_close()
