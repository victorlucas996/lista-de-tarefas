"""
Backend simples em Python (usando apenas bibliotecas nativas, sem precisar instalar nada).
Ele faz duas coisas:
1. Entrega os arquivos do Frontend (index.html, style.css e script.js) para o navegador.
2. Disponibiliza uma API simples (/api/tarefas) para listar, criar, atualizar e remover tarefas,
   salvando os dados em um arquivo JSON local (tarefas.json).
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shutil
import sys
import tempfile
import threading
from urllib.parse import parse_qs, urlparse

# Pasta onde este arquivo está salvo (para encontrar o HTML, o CSS, o JS e o JSON)
PASTA_ATUAL = os.path.dirname(os.path.abspath(__file__))
ARQUIVO_DADOS = os.path.join(PASTA_ATUAL, "tarefas.json")
TAMANHO_MAXIMO_CORPO = 1024 * 1024  # 1 MB
TAMANHO_MAXIMO_TEXTO = 300


def obter_porta():
    """Obtém a porta da variável de ambiente PORT ou usa 8000 como padrão."""
    valor = os.environ.get("PORT", "8000")
    try:
        porta = int(valor)
        if 1 <= porta <= 65535:
            return porta
    except ValueError:
        pass
    print(f"Aviso: PORT='{valor}' inválida; usando porta 8000.", file=sys.stderr)
    return 8000


PORTA = obter_porta()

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
        if not isinstance(dados, list):
            raise ValueError("O arquivo JSON deve conter uma lista de tarefas.")
        return [
            {
                "id": int(t["id"]),
                "texto": str(t["texto"]),
                "concluida": bool(t.get("concluida", False)),
            }
            for t in dados
        ]
    except (OSError, ValueError, KeyError, TypeError) as erro:
        backup = f"{ARQUIVO_DADOS}.bak"
        try:
            shutil.copy2(ARQUIVO_DADOS, backup)
            print(
                f"Aviso: erro ao ler {ARQUIVO_DADOS} ({erro}). Backup salvo em {backup}.",
                file=sys.stderr,
            )
        except OSError:
            print(
                f"Aviso: erro ao ler {ARQUIVO_DADOS} ({erro}). Usando lista inicial.",
                file=sys.stderr,
            )
        return [dict(t) for t in TAREFAS_INICIAIS]


def salvar_tarefas(lista_tarefas):
    """Salva a lista de tarefas no arquivo JSON de forma atômica."""
    pasta = os.path.dirname(ARQUIVO_DADOS) or "."
    fd, caminho_temp = tempfile.mkstemp(prefix=".tarefas_", suffix=".tmp", dir=pasta)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
            json.dump(lista_tarefas, arquivo, ensure_ascii=False, indent=2)
        os.replace(caminho_temp, ARQUIVO_DADOS)
    except Exception:
        if os.path.exists(caminho_temp):
            os.remove(caminho_temp)
        raise


trava_dados = threading.Lock()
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
            self.send_header("Content-Length", str(len(conteudo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(conteudo)
        except FileNotFoundError:
            self.send_error(404, f"Arquivo não encontrado: {nome_arquivo}")

    def enviar_json(self, status, dados):
        resposta = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(resposta)))
        self.end_headers()
        self.wfile.write(resposta)

    def do_GET(self):
        """Chamado quando o navegador pede uma página, arquivo ou dados."""
        rota = urlparse(self.path).path

        if rota == "/":
            self.enviar_arquivo("index.html", "text/html; charset=utf-8")
        elif rota == "/style.css":
            self.enviar_arquivo("style.css", "text/css; charset=utf-8")
        elif rota == "/script.js":
            self.enviar_arquivo("script.js", "application/javascript; charset=utf-8")
        elif rota == "/api/tarefas":
            with trava_dados:
                copia = [dict(t) for t in tarefas]
            self.enviar_json(200, copia)
        else:
            self.enviar_json(404, {"erro": "Rota não encontrada"})

    def _ler_json(self):
        """Lê e converte o corpo da requisição de JSON para dicionário Python."""
        cabecalho_tamanho = self.headers.get("Content-Length", "0")
        try:
            tamanho = int(cabecalho_tamanho)
        except ValueError:
            self.enviar_json(400, {"erro": "Content-Length inválido"})
            return None

        if tamanho < 0 or tamanho > TAMANHO_MAXIMO_CORPO:
            self.enviar_json(413, {"erro": "Tamanho da requisição inválido ou muito grande"})
            return None

        try:
            corpo = self.rfile.read(tamanho).decode("utf-8")
        except UnicodeDecodeError:
            self.enviar_json(400, {"erro": "Codificação UTF-8 inválida"})
            return None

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

    def _validar_texto(self, valor, mensagem_vazio):
        """Valida se o texto é string não vazia dentro do limite permitido."""
        if not isinstance(valor, str):
            self.enviar_json(400, {"erro": "O campo 'texto' deve ser uma string"})
            return None
        texto = valor.strip()
        if not texto:
            self.enviar_json(400, {"erro": mensagem_vazio})
            return None
        if len(texto) > TAMANHO_MAXIMO_TEXTO:
            self.enviar_json(
                400,
                {"erro": f"O texto da tarefa deve ter no máximo {TAMANHO_MAXIMO_TEXTO} caracteres"},
            )
            return None
        return texto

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

        texto = self._validar_texto(
            dados.get("texto", ""), "Digite uma tarefa antes de enviar"
        )
        if texto is None:
            return

        with trava_dados:
            nova_tarefa = {"id": proximo_id, "texto": texto, "concluida": False}
            nova_lista = [dict(t) for t in tarefas] + [nova_tarefa]
            try:
                salvar_tarefas(nova_lista)
            except OSError:
                self.enviar_json(500, {"erro": "Erro ao salvar tarefa no disco"})
                return
            tarefas.append(nova_tarefa)
            proximo_id += 1

        self.enviar_json(201, nova_tarefa)

    def do_PATCH(self):
        """Atualiza o texto ou o status (concluida) de uma tarefa pelo id."""
        if urlparse(self.path).path != "/api/tarefas":
            self.enviar_json(404, {"erro": "Rota não encontrada"})
            return

        id_alvo = self._obter_id_query()
        if id_alvo is None:
            return

        dados = self._ler_json()
        if dados is None:
            return

        if "texto" not in dados and "concluida" not in dados:
            self.enviar_json(400, {"erro": "Informe 'texto' ou 'concluida' para atualizar"})
            return

        novo_texto = None
        if "texto" in dados:
            novo_texto = self._validar_texto(
                dados["texto"], "O texto da tarefa não pode ficar vazio"
            )
            if novo_texto is None:
                return

        if "concluida" in dados and not isinstance(dados["concluida"], bool):
            self.enviar_json(400, {"erro": "O campo 'concluida' deve ser booleano"})
            return

        with trava_dados:
            indice = next((i for i, t in enumerate(tarefas) if t["id"] == id_alvo), None)
            if indice is None:
                self.enviar_json(404, {"erro": "Tarefa não encontrada"})
                return

            nova_lista = [dict(t) for t in tarefas]
            if novo_texto is not None:
                nova_lista[indice]["texto"] = novo_texto
            if "concluida" in dados:
                nova_lista[indice]["concluida"] = dados["concluida"]

            try:
                salvar_tarefas(nova_lista)
            except OSError:
                self.enviar_json(500, {"erro": "Erro ao salvar alteração no disco"})
                return

            tarefas[indice] = nova_lista[indice]
            tarefa_atualizada = dict(tarefas[indice])

        self.enviar_json(200, tarefa_atualizada)

    def do_DELETE(self):
        """Apaga uma tarefa pelo id ou limpa todas as concluídas."""
        rota = urlparse(self.path).path

        if rota == "/api/tarefas/concluidas":
            with trava_dados:
                nova_lista = [dict(t) for t in tarefas if not t["concluida"]]
                removidas = len(tarefas) - len(nova_lista)
                if removidas == 0:
                    self.enviar_json(200, {"ok": True, "removidas": 0})
                    return
                try:
                    salvar_tarefas(nova_lista)
                except OSError:
                    self.enviar_json(500, {"erro": "Erro ao salvar alteração no disco"})
                    return
                tarefas[:] = nova_lista
            self.enviar_json(200, {"ok": True, "removidas": removidas})
            return

        if rota != "/api/tarefas":
            self.enviar_json(404, {"erro": "Rota não encontrada"})
            return

        id_alvo = self._obter_id_query()
        if id_alvo is None:
            return

        with trava_dados:
            nova_lista = [dict(t) for t in tarefas if t["id"] != id_alvo]
            if len(nova_lista) == len(tarefas):
                self.enviar_json(404, {"erro": "Tarefa não encontrada"})
                return
            try:
                salvar_tarefas(nova_lista)
            except OSError:
                self.enviar_json(500, {"erro": "Erro ao salvar alteração no disco"})
                return
            tarefas[:] = nova_lista

        self.enviar_json(200, {"ok": True})


if __name__ == "__main__":
    servidor = ThreadingHTTPServer(("127.0.0.1", PORTA), ServidorSimples)
    print(f"Servidor rodando! Abra no navegador: http://127.0.0.1:{PORTA}")
    print("Para parar o servidor, pressione Ctrl + C no terminal.")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
        servidor.server_close()
